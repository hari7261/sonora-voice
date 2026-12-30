"""Health, metrics auth, public widget CORS isolation (SEC-06), and ops endpoints tests."""

from __future__ import annotations

import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_health_ready_metrics_and_security_headers(client: AsyncClient) -> None:
    live = await client.get("/health/live")
    assert live.status_code == 200
    assert live.headers.get("x-correlation-id")
    assert live.headers.get("x-content-type-options") == "nosniff"
    assert live.headers.get("x-frame-options") == "DENY"

    ready = await client.get("/health/ready")
    assert ready.status_code == 200
    assert ready.json()["postgres"] is True

    # Metrics requires internal service token when configured
    from app.core.config import get_settings

    m_denied = await client.get("/metrics")
    assert m_denied.status_code == 401
    m_ok = await client.get(
        "/metrics", headers={"X-Internal-Service-Token": get_settings().internal_service_token}
    )
    assert m_ok.status_code == 200
    assert "vachaspati_http_requests_total" in m_ok.text


@pytest.mark.asyncio
async def test_sec06_widget_rejects_unapproved_origin_without_cors_reflection(
    client: AsyncClient, clean_tables: None
) -> None:
    evil = await client.post(
        "/api/v1/agents/11111111-1111-4111-8111-111111111111/chat",
        headers={"Origin": "https://evil.example.com"},
        json={"text": "hello"},
    )
    assert evil.status_code == 403
    assert "access-control-allow-origin" not in {k.lower() for k in evil.headers}


@pytest.mark.asyncio
async def test_public_endpoints_and_internal_metering_auth(
    client: AsyncClient, clean_tables: None
) -> None:
    cat = await client.get("/api/public/catalog")
    assert cat.status_code == 200
    assert "plans" in cat.json() and "models" in cat.json()

    ann = await client.get("/api/public/announcements")
    assert ann.status_code == 200

    # Internal voice metering rejects external callers without internal token
    meter = await client.post(
        "/api/v1/voice/sessions/11111111-1111-4111-8111-111111111111/meter",
        json={"duration_seconds": 5},
    )
    assert meter.status_code == 401
