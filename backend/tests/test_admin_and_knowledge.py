"""Real-PostgreSQL tests for Super Admin MFA, SEC-02/SEC-04, RAG tenant isolation, and tool SSRF blocking."""

from __future__ import annotations

import time

import pytest
from httpx import AsyncClient
from sqlalchemy import text

from app.core.security import compute_totp
from app.database.session import SCHEMA, db_session


@pytest.mark.asyncio
async def test_superadmin_mfa_enrollment_login_and_replay_rejection(
    client: AsyncClient, origin_headers: dict[str, str], clean_tables: None
) -> None:
    # Register normal user
    r = await client.post(
        "/api/auth/register",
        headers=origin_headers,
        json={"email": "boss@example.com", "password": "SuperSecretPassword!1", "displayName": "Boss"},
    )
    assert r.status_code == 201

    # Explicitly grant superadmin role in DB (never via public signup!)
    async with db_session() as db:
        await db.execute(
            text(
                f"""
                INSERT INTO {SCHEMA}.vachaspati_admin_roles (user_id, role, active)
                SELECT id, 'superadmin', true FROM {SCHEMA}.vachaspati_users WHERE email = 'boss@example.com'
                """
            )
        )
        await db.commit()

    # Enroll MFA
    enroll = await client.post(
        "/api/admin/auth/enroll",
        headers=origin_headers,
        json={"password": "SuperSecretPassword!1"},
    )
    assert enroll.status_code == 200
    secret = enroll.json()["secret"]

    # Confirm MFA with fresh TOTP code
    counter = int(time.time() // 30)
    code = compute_totp(secret, counter)
    confirm = await client.post("/api/admin/auth/confirm", headers=origin_headers, json={"code": code})
    assert confirm.status_code == 200

    # Admin overview works
    ov = await client.get("/api/admin/overview")
    assert ov.status_code == 200
    assert ov.json()["stats"]["users"] == 1

    # Logout admin & verify replay of exact same TOTP code is REJECTED
    await client.post("/api/admin/auth/logout", headers=origin_headers)
    replay = await client.post(
        "/api/admin/auth/login",
        headers=origin_headers,
        json={"email": "boss@example.com", "password": "SuperSecretPassword!1", "code": code},
    )
    assert replay.status_code == 401

    # Next counter succeeds
    fresh_code = compute_totp(secret, counter + 1)
    ok = await client.post(
        "/api/admin/auth/login",
        headers=origin_headers,
        json={"email": "boss@example.com", "password": "SuperSecretPassword!1", "code": fresh_code},
    )
    assert ok.status_code == 200
    assert ok.json()["role"] == "superadmin"

    # Non-admin cannot access admin endpoints after admin logout
    await client.post("/api/admin/auth/logout", headers=origin_headers)
    denied = await client.get("/api/admin/overview")
    assert denied.status_code == 403


@pytest.mark.asyncio
async def test_knowledge_rag_isolation_and_tool_ssrf_gate(
    client: AsyncClient, origin_headers: dict[str, str], clean_tables: None
) -> None:
    await client.post(
        "/api/auth/register",
        headers=origin_headers,
        json={"email": "rag-a@example.com", "password": "ValidPassword!1234", "displayName": "RAG A"},
    )
    ag = await client.post(
        "/api/console/agents",
        headers=origin_headers,
        json={"name": "Docs Bot", "instructions": "Answer from docs", "interactionMode": "text"},
    )
    agent_id = ag.json()["id"]

    kb = await client.post(
        "/api/console/knowledge",
        headers=origin_headers,
        json={
            "name": "Refund Policy",
            "sourceType": "markdown",
            "content": "Customers receive full refunds within fourteen calendar days of purchase.",
            "agentIds": [agent_id],
        },
    )
    assert kb.status_code == 201
    source_id = kb.json()["id"]

    search = await client.post(
        f"/api/console/knowledge/{source_id}/search",
        headers=origin_headers,
        json={"query": "refunds fourteen days"},
    )
    assert search.status_code == 200
    assert len(search.json()["results"]) == 1

    # SSRF tool creation blocked immediately for private metadata IP
    bad_tool = await client.post(
        f"/api/console/agents/{agent_id}/tools",
        headers=origin_headers,
        json={"name": "meta_fetch", "endpointUrl": "http://169.254.169.254/latest/meta-data/"},
    )
    assert bad_tool.status_code == 400

    # Tool requiring confirmation pauses before executing outbound call
    good_tool = await client.post(
        f"/api/console/agents/{agent_id}/tools",
        headers=origin_headers,
        json={
            "name": "order_cancel",
            "endpointUrl": "https://93.184.216.34/cancel",
            "requiresConfirmation": True,
        },
    )
    assert good_tool.status_code == 201
    tool_id = good_tool.json()["id"]
    exec_pending = await client.post(
        f"/api/console/agents/{agent_id}/tools/{tool_id}/execute",
        headers=origin_headers,
        json={"arguments": {"order_id": "123"}, "confirmed": False},
    )
    assert exec_pending.status_code == 202
    assert exec_pending.json()["status"] == "pending_confirmation"

    # Cross-tenant RAG search must return empty results
    await client.post("/api/auth/logout", headers=origin_headers)
    await client.post(
        "/api/auth/register",
        headers=origin_headers,
        json={"email": "rag-b@example.com", "password": "ValidPassword!1234", "displayName": "RAG B"},
    )
    cross_search = await client.post(
        f"/api/console/knowledge/{source_id}/search",
        headers=origin_headers,
        json={"query": "refunds fourteen days"},
    )
    assert cross_search.status_code == 200
    assert cross_search.json()["results"] == []
