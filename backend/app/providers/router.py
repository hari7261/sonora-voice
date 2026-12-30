"""Live service health probes and model/plan catalog endpoints."""

from __future__ import annotations

import asyncio
import base64
import json
import time
from typing import Any

import httpx
from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import workspace_roles
from app.core.config import get_settings
from app.core.redis import redis_ping
from app.database.session import SCHEMA, db_ping, get_db

router = APIRouter(tags=["providers"])


async def _probe_http(service: str, url: str | None, headers: dict[str, str] | None = None) -> dict[str, Any]:
    if not url:
        return {
            "service": service,
            "status": "not_configured",
            "latency_ms": None,
            "details": "Provider credentials or URL absent",
        }
    started = time.monotonic()
    try:
        async with httpx.AsyncClient(timeout=6.5) as client:
            resp = await client.get(url, headers=headers)
        latency = int((time.monotonic() - started) * 1000)
        status = "healthy" if resp.status_code < 300 else ("degraded" if resp.status_code in (401, 403) else "unavailable")
        return {"service": service, "status": status, "latency_ms": latency, "details": f"HTTP {resp.status_code}"}
    except Exception:
        latency = int((time.monotonic() - started) * 1000)
        return {"service": service, "status": "unavailable", "latency_ms": latency, "details": "Provider unreachable or timed out"}


async def actual_service_health() -> list[dict[str, Any]]:
    settings = get_settings()
    started = time.monotonic()
    pg_ok = await db_ping()
    db_check = {
        "service": "postgres",
        "status": "healthy" if pg_ok else "unavailable",
        "latency_ms": int((time.monotonic() - started) * 1000),
        "details": "Database query completed" if pg_ok else "Database unavailable",
    }

    rd_check: dict[str, Any]
    if not settings.redis_url:
        rd_check = {"service": "redis", "status": "not_configured", "latency_ms": None, "details": "REDIS_URL absent"}
    else:
        r_start = time.monotonic()
        r_ok = await redis_ping()
        rd_check = {
            "service": "redis",
            "status": "healthy" if r_ok else "unavailable",
            "latency_ms": int((time.monotonic() - r_start) * 1000),
            "details": "PING OK" if r_ok else "Redis unreachable",
        }

    openrouter_headers = {"Authorization": f"Bearer {settings.openrouter_api_key}"} if settings.openrouter_api_key else None
    worker_url = f"{settings.voice_worker_url}/health" if settings.voice_worker_url else None
    razorpay_headers = None
    if settings.razorpay_key_id and settings.razorpay_key_secret:
        token = base64.b64encode(f"{settings.razorpay_key_id}:{settings.razorpay_key_secret}".encode()).decode("ascii")
        razorpay_headers = {"Authorization": f"Basic {token}"}
    resend_headers = {"Authorization": f"Bearer {settings.resend_api_key}"} if settings.resend_api_key else None

    probes = await asyncio.gather(
        _probe_http("openrouter", f"{settings.openrouter_base_url.rstrip('/')}/models" if openrouter_headers else None, openrouter_headers),
        _probe_http("voice_engine", worker_url),
        _probe_http("livekit", settings.livekit_url.replace("wss://", "https://").replace("ws://", "http://") if settings.livekit_configured else None),
        _probe_http("razorpay", "https://api.razorpay.com/v1/orders?count=1" if razorpay_headers else None, razorpay_headers),
        _probe_http("resend", "https://api.resend.com/domains" if resend_headers else None, resend_headers),
    )
    return [db_check, rd_check, *probes]


async def record_service_health(db: AsyncSession) -> list[dict[str, Any]]:
    results = await actual_service_health()
    await db.execute(
        text(
            f"""
            INSERT INTO {SCHEMA}.vachaspati_service_checks (service, status, latency_ms, details)
            SELECT value->>'service', value->>'status', NULLIF(value->>'latency_ms', '')::integer, value->>'details'
            FROM jsonb_array_elements(CAST(:payload AS jsonb)) AS value
            """
        ),
        {"payload": json.dumps(results)},
    )
    await db.commit()
    return results


@router.get("/api/public/catalog")
async def public_catalog(db: AsyncSession = Depends(get_db)) -> JSONResponse:
    models = (
        await db.execute(
            text(
                f"""
                SELECT id, name, capability, description
                FROM {SCHEMA}.vachaspati_voice_models
                WHERE enabled = true ORDER BY capability, name
                """
            )
        )
    ).mappings().all()
    plans = (
        await db.execute(
            text(
                f"""
                SELECT code, name, monthly_credits, daily_limit, weekly_limit, monthly_limit, concurrency_limit
                FROM {SCHEMA}.vachaspati_plans
                WHERE enabled = true ORDER BY monthly_credits ASC
                """
            )
        )
    ).mappings().all()
    return JSONResponse(
        {"models": [dict(m) for m in models], "plans": [dict(p) for p in plans]},
        headers={"Cache-Control": "public, max-age=30"},
    )


@router.get(
    "/api/console/models",
    dependencies=[Depends(workspace_roles("owner", "admin", "developer", "viewer"))],
)
async def console_models(db: AsyncSession = Depends(get_db)) -> JSONResponse:
    rows = (
        await db.execute(
            text(
                f"""
                SELECT id, name, capability, description, enabled, config
                FROM {SCHEMA}.vachaspati_voice_models
                WHERE enabled = true ORDER BY capability, name
                """
            )
        )
    ).mappings().all()
    return JSONResponse(
        {"models": [dict(r) for r in rows]},
        headers={"Cache-Control": "no-store"},
    )
