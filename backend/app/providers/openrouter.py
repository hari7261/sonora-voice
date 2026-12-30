"""OpenRouter LLM provider adapter with live catalog verification, ordered failover, streaming, and circuit breaker."""

from __future__ import annotations

import json
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.exceptions import AppError, ServiceUnavailableError
from app.core.logging import get_logger
from app.core.metrics import PROVIDER_REQUEST_FAILURES
from app.core.redis import cache_delete, cache_get_json, cache_set_json
from app.database.session import SCHEMA
from app.providers.openrouter_utils import (
    FREE_ROUTER_ID,
    FallbackPreference,
    FreeTextModel,
    arrange_fallbacks,
    chunk_model_failover_batches,
    extract_free_text_models,
    is_openrouter_model_id,
    sanitize_assistant_text,
)

logger = get_logger(__name__)

_CATALOG_CACHE_KEY = "openrouter:free_catalog:v1"
_PREFS_CACHE_KEY = "openrouter:fallback_prefs:v1"
_FLAG_CACHE_KEY = "openrouter:fallbacks_enabled:v1"

# Lightweight in-process circuit breaker for catalog endpoint
_catalog_failures = 0
_catalog_open_until = 0.0


@dataclass(frozen=True)
class AiResponse:
    text: str
    model_used: str | None
    free_fallbacks_offered: int
    prompt_tokens: int = 0
    completion_tokens: int = 0


async def fetch_live_free_models(force_fresh: bool = False) -> list[FreeTextModel]:
    global _catalog_failures, _catalog_open_until
    if not force_fresh:
        cached = await cache_get_json(_CATALOG_CACHE_KEY)
        if isinstance(cached, list) and cached:
            return [FreeTextModel(**item) for item in cached]
        if time.monotonic() < _catalog_open_until:
            raise ServiceUnavailableError("OpenRouter catalog circuit open")

    url = f"{get_settings().openrouter_base_url.rstrip('/')}/models"
    try:
        async with httpx.AsyncClient(timeout=9.0) as client:
            resp = await client.get(url)
        if resp.status_code != 200:
            raise ServiceUnavailableError(f"OPENROUTER_CATALOG_{resp.status_code}")
        body = resp.json()
        if not isinstance(body, dict) or "data" not in body:
            raise ServiceUnavailableError("OPENROUTER_CATALOG_INVALID")
        models = extract_free_text_models(body["data"])
        if not models:
            raise ServiceUnavailableError("OPENROUTER_CATALOG_NO_ELIGIBLE_MODELS")
        _catalog_failures = 0
        _catalog_open_until = 0.0
        await cache_set_json(
            _CATALOG_CACHE_KEY,
            [{"id": m.id, "name": m.name, "context_length": m.context_length} for m in models],
            ttl_seconds=180,
        )
        return models
    except Exception:
        _catalog_failures += 1
        if _catalog_failures >= 3:
            _catalog_open_until = time.monotonic() + 30.0
        raise


async def clear_fallback_caches() -> None:
    await cache_delete(_PREFS_CACHE_KEY)
    await cache_delete(_FLAG_CACHE_KEY)


async def get_fallback_preferences(db: AsyncSession) -> list[FallbackPreference]:
    cached = await cache_get_json(_PREFS_CACHE_KEY)
    if isinstance(cached, list):
        return [FallbackPreference(**item) for item in cached]
    rows = (
        await db.execute(
            text(
                f"""
                SELECT model_id, enabled, priority
                FROM {SCHEMA}.vachaspati_openrouter_fallbacks
                ORDER BY priority, model_id
                """
            )
        )
    ).mappings().all()
    prefs = [FallbackPreference(r["model_id"], bool(r["enabled"]), int(r["priority"])) for r in rows]
    await cache_set_json(
        _PREFS_CACHE_KEY,
        [{"model_id": p.model_id, "enabled": p.enabled, "priority": p.priority} for p in prefs],
        ttl_seconds=60,
    )
    return prefs


async def get_verified_db_free_models(db: AsyncSession) -> list[FreeTextModel]:
    rows = (
        await db.execute(
            text(
                f"""
                SELECT model_id, name, context_length
                FROM {SCHEMA}.vachaspati_openrouter_fallbacks
                WHERE enabled = true
                  AND catalog_available = true
                  AND prompt_price = 0
                  AND completion_price = 0
                  AND context_length >= 8192
                  AND (model_id LIKE '%:free' OR model_id = :router_id)
                  AND last_verified_at > now() - interval '24 hours'
                ORDER BY priority, model_id
                """
            ),
            {"router_id": FREE_ROUTER_ID},
        )
    ).mappings().all()
    return [FreeTextModel(id=r["model_id"], name=r["name"], context_length=int(r["context_length"])) for r in rows]


async def fallbacks_enabled(db: AsyncSession) -> bool:
    cached = await cache_get_json(_FLAG_CACHE_KEY)
    if isinstance(cached, bool):
        return cached
    row = (
        await db.execute(
            text(
                f"""
                SELECT value FROM {SCHEMA}.vachaspati_platform_settings
                WHERE key = 'openrouter_free_fallbacks_enabled' LIMIT 1
                """
            )
        )
    ).first()
    enabled = (row[0] is not False) if row else True
    await cache_set_json(_FLAG_CACHE_KEY, enabled, ttl_seconds=60)
    return enabled


async def eligible_model_chain(db: AsyncSession, primary: str) -> list[str]:
    prefs = await get_fallback_preferences(db)
    try:
        catalog = await fetch_live_free_models(force_fresh=False)
        return arrange_fallbacks(primary, catalog, prefs)
    except Exception:
        recent = await get_verified_db_free_models(db)
        if recent:
            return arrange_fallbacks(primary, recent, prefs)
        raise


async def sync_free_fallback_registry(db: AsyncSession) -> dict[str, int]:
    models = await fetch_live_free_models(force_fresh=True)
    await db.execute(
        text(f"UPDATE {SCHEMA}.vachaspati_openrouter_fallbacks SET catalog_available = false, updated_at = now()")
    )
    for idx, model in enumerate(models):
        rank = 99999 if model.id == FREE_ROUTER_ID else 500 + idx
        await db.execute(
            text(
                f"""
                INSERT INTO {SCHEMA}.vachaspati_openrouter_fallbacks
                  (model_id, name, priority, enabled, catalog_available, context_length, prompt_price, completion_price, last_verified_at)
                VALUES (:id, :name, :rank, true, true, :ctx, 0, 0, now())
                ON CONFLICT (model_id) DO UPDATE SET
                  name = excluded.name,
                  catalog_available = true,
                  context_length = excluded.context_length,
                  prompt_price = 0,
                  completion_price = 0,
                  last_verified_at = now(),
                  updated_at = now()
                """
            ),
            {"id": model.id, "name": model.name, "rank": rank, "ctx": model.context_length},
        )
    unavailable = (
        await db.execute(
            text(f"SELECT count(*)::int FROM {SCHEMA}.vachaspati_openrouter_fallbacks WHERE catalog_available = false")
        )
    ).scalar_one()
    await db.commit()
    await clear_fallback_caches()
    return {"models": len(models), "nowUnavailable": int(unavailable)}


async def _request_batch(
    api_key: str,
    batch: list[str],
    messages: list[dict[str, str]],
    timeout_s: float,
    max_tokens: int = 1024,
) -> AiResponse:
    settings = get_settings()
    payload: dict[str, object] = {
        "max_tokens": max_tokens,
        "temperature": 0.2,
        "top_p": 0.9,
        "stream": False,
        "messages": messages,
    }
    if len(batch) > 1:
        payload["models"] = batch
    else:
        payload["model"] = batch[0]

    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_key}",
        "HTTP-Referer": settings.app_origin or "https://localhost",
        "X-Title": "Vachaspati AI",
    }
    url = f"{settings.openrouter_base_url.rstrip('/')}/chat/completions"
    async with httpx.AsyncClient(timeout=timeout_s) as client:
        resp = await client.post(url, headers=headers, json=payload)
    if resp.status_code >= 400:
        PROVIDER_REQUEST_FAILURES.labels(provider="openrouter", reason=f"http_{resp.status_code}").inc()
        raise ServiceUnavailableError(f"OPENROUTER_{resp.status_code}")
    body = resp.json()
    choices = body.get("choices") or []
    raw_content = choices[0].get("message", {}).get("content", "") if choices else ""
    answer = sanitize_assistant_text(raw_content if isinstance(raw_content, str) else "")
    if not answer:
        PROVIDER_REQUEST_FAILURES.labels(provider="openrouter", reason="empty").inc()
        raise ServiceUnavailableError("OPENROUTER_EMPTY")
    usage = body.get("usage") or {}
    return AiResponse(
        text=answer[:6000],
        model_used=body.get("model") if isinstance(body.get("model"), str) else None,
        free_fallbacks_offered=max(0, len(batch) - 1),
        prompt_tokens=int(usage.get("prompt_tokens") or 0),
        completion_tokens=int(usage.get("completion_tokens") or 0),
    )


async def generate_reply(
    db: AsyncSession, model: str, messages: list[dict[str, str]], max_tokens: int = 1024
) -> AiResponse:
    settings = get_settings()
    if not settings.openrouter_api_key:
        raise ServiceUnavailableError("OPENROUTER_NOT_CONFIGURED")
    if not is_openrouter_model_id(model):
        raise AppError("INVALID_MODEL", 400)
    if settings.openrouter_free_only and not (model.endswith(":free") or model == FREE_ROUTER_ID):
        raise AppError("Paid models are disabled by free-only policy", 403)

    models = [model]
    try:
        if await fallbacks_enabled(db):
            models = await eligible_model_chain(db, model)
    except Exception:
        logger.warning("openrouter_fallback_catalog_unavailable", primary=model)

    batches = chunk_model_failover_batches(models, batch_size=3, max_total=12)
    deadline = time.monotonic() + 45.0
    last_err: Exception = ServiceUnavailableError("OPENROUTER_UNAVAILABLE")

    for i, batch in enumerate(batches):
        remaining = deadline - time.monotonic()
        if remaining < 2.5:
            break
        per_attempt = remaining if i == len(batches) - 1 else min(18.0, remaining)
        try:
            result = await _request_batch(
                settings.openrouter_api_key, batch, messages, per_attempt, max_tokens=max_tokens
            )
            return AiResponse(
                text=result.text,
                model_used=result.model_used,
                free_fallbacks_offered=max(0, len(models) - 1),
                prompt_tokens=result.prompt_tokens,
                completion_tokens=result.completion_tokens,
            )
        except Exception as exc:
            last_err = exc
    raise last_err


async def stream_reply(
    db: AsyncSession, model: str, messages: list[dict[str, str]], max_tokens: int = 512
) -> AsyncIterator[str]:
    """Stream text deltas from OpenRouter. Never retries once any token has been yielded."""
    settings = get_settings()
    if not settings.openrouter_api_key:
        raise ServiceUnavailableError("OPENROUTER_NOT_CONFIGURED")
    if not is_openrouter_model_id(model):
        raise AppError("INVALID_MODEL", 400)
    if settings.openrouter_free_only and not (model.endswith(":free") or model == FREE_ROUTER_ID):
        raise AppError("Paid models are disabled by free-only policy", 403)

    models = [model]
    try:
        if await fallbacks_enabled(db):
            models = await eligible_model_chain(db, model)
    except Exception:
        logger.warning("openrouter_fallback_catalog_unavailable_stream", primary=model)

    batch = chunk_model_failover_batches(models, batch_size=3, max_total=3)[0]
    payload: dict[str, object] = {
        "max_tokens": max_tokens,
        "temperature": 0.2,
        "top_p": 0.9,
        "stream": True,
        "messages": messages,
    }
    if len(batch) > 1:
        payload["models"] = batch
    else:
        payload["model"] = batch[0]

    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {settings.openrouter_api_key}",
        "HTTP-Referer": settings.app_origin or "https://localhost",
        "X-Title": "Vachaspati AI",
    }
    url = f"{settings.openrouter_base_url.rstrip('/')}/chat/completions"
    emitted_any = False
    async with (
        httpx.AsyncClient(timeout=httpx.Timeout(connect=10.0, read=45.0, write=8.0, pool=10.0)) as client,
        client.stream("POST", url, headers=headers, json=payload) as resp,
    ):
        if resp.status_code >= 400:
            PROVIDER_REQUEST_FAILURES.labels(provider="openrouter", reason=f"stream_http_{resp.status_code}").inc()
            raise ServiceUnavailableError(f"OPENROUTER_{resp.status_code}")
        async for line in resp.aiter_lines():
            if not line or not line.startswith("data:"):
                continue
            raw = line[5:].strip()
            if raw == "[DONE]":
                break
            try:
                event = json.loads(raw)
            except json.JSONDecodeError:
                continue
            delta = (event.get("choices") or [{}])[0].get("delta", {}).get("content")
            if isinstance(delta, str) and delta:
                emitted_any = True
                yield delta
    if not emitted_any:
        raise ServiceUnavailableError("OPENROUTER_EMPTY_STREAM")
