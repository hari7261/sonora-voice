"""Real-PostgreSQL integration tests for auth, sessions, API keys, CSRF, and cross-tenant isolation."""

from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy import text

from app.core.security import sha256_hex
from app.database.session import SCHEMA, db_session


async def _register(client: AsyncClient, origin: dict[str, str], email: str, name: str = "User") -> dict:
    r = await client.post(
        "/api/auth/register",
        headers=origin,
        json={"email": email, "password": "ValidPassword!1234", "displayName": name},
    )
    assert r.status_code == 201, r.text
    return r.json()


@pytest.mark.asyncio
async def test_auth_lifecycle_and_csrf(client: AsyncClient, origin_headers: dict[str, str], clean_tables: None) -> None:
    # Missing Origin on state-changing auth route must be blocked (CSRF)
    bad_csrf = await client.post(
        "/api/auth/register",
        json={"email": "csrf@example.com", "password": "ValidPassword!1234", "displayName": "CSRF"},
    )
    assert bad_csrf.status_code == 403

    # Register + /me
    reg = await _register(client, origin_headers, "alice@example.com", "Alice")
    assert reg["user"]["email"] == "alice@example.com"
    me = await client.get("/api/auth/me")
    assert me.status_code == 200 and me.json()["authenticated"] is True

    # Duplicate email returns 409
    dup = await client.post(
        "/api/auth/register",
        headers=origin_headers,
        json={"email": "alice@example.com", "password": "ValidPassword!1234", "displayName": "Alice2"},
    )
    assert dup.status_code == 409

    # Logout revokes session
    out = await client.post("/api/auth/logout", headers=origin_headers)
    assert out.status_code == 200
    me_after = await client.get("/api/auth/me")
    assert me_after.json()["authenticated"] is False

    # Bad login returns 401; good login returns 200
    bad = await client.post(
        "/api/auth/login",
        headers=origin_headers,
        json={"email": "alice@example.com", "password": "WrongPassword!1234"},
    )
    assert bad.status_code == 401
    good = await client.post(
        "/api/auth/login",
        headers=origin_headers,
        json={"email": "alice@example.com", "password": "ValidPassword!1234"},
    )
    assert good.status_code == 200


@pytest.mark.asyncio
async def test_cross_tenant_isolation_and_api_keys(
    client: AsyncClient, origin_headers: dict[str, str], clean_tables: None
) -> None:
    # Tenant A registers and creates an agent + API key + support ticket
    await _register(client, origin_headers, "tenant-a@example.com", "Tenant A")
    ag_resp = await client.post(
        "/api/console/agents",
        headers=origin_headers,
        json={"name": "Alpha Bot", "instructions": "Be helpful", "language": "en", "interactionMode": "text"},
    )
    assert ag_resp.status_code == 201
    agent_a_id = ag_resp.json()["id"]

    key_resp = await client.post(
        "/api/console/keys",
        headers=origin_headers,
        json={"label": "Dev Key", "scopes": ["agents:read", "usage:read"]},
    )
    assert key_resp.status_code == 201
    api_key_a = key_resp.json()["key"]
    key_a_id = key_resp.json()["id"]

    t_resp = await client.post(
        "/api/support/tickets",
        headers=origin_headers,
        json={"subject": "Billing question", "category": "billing", "message": "Please check invoice."},
    )
    assert t_resp.status_code == 201
    ticket_a_id = t_resp.json()["id"]

    # Developer API key scope enforcement: agents:read succeeds, agents:write fails (403)
    v1_list = await client.get("/api/v1/agents", headers={"Authorization": f"Bearer {api_key_a}"})
    assert v1_list.status_code == 200
    assert len(v1_list.json()["data"]) == 1
    v1_write = await client.post(
        "/api/v1/agents",
        headers={"Authorization": f"Bearer {api_key_a}"},
        json={"name": "Blocked", "llm_model": "nvidia/nemotron-3.5-lightning:free"},
    )
    assert v1_write.status_code == 403

    # Logout Tenant A, login Tenant B
    await client.post("/api/auth/logout", headers=origin_headers)
    await _register(client, origin_headers, "tenant-b@example.com", "Tenant B")

    # Tenant B must NOT read/modify/delete Tenant A's agent, key, or support ticket
    assert (await client.patch(f"/api/console/agents/{agent_a_id}", headers=origin_headers, json={"name": "Hijack"})).status_code == 404
    assert (await client.delete(f"/api/console/agents/{agent_a_id}", headers=origin_headers)).status_code == 404
    assert (await client.delete(f"/api/console/keys/{key_a_id}", headers=origin_headers)).status_code == 404
    assert (await client.get(f"/api/support/tickets/{ticket_a_id}")).status_code == 404
    assert (await client.post(f"/api/support/tickets/{ticket_a_id}", headers=origin_headers, json={"message": "Sneaky"})).status_code == 404

    # Viewer role restriction (SEC-05): viewer cannot spend credits via /test
    async with db_session() as db:
        await db.execute(
            text(f"UPDATE {SCHEMA}.vachaspati_account_members SET role = 'viewer' WHERE user_id = (SELECT id FROM {SCHEMA}.vachaspati_users WHERE email = 'tenant-b@example.com')")
        )
        await db.commit()
    test_attempt = await client.post(
        f"/api/console/agents/{agent_a_id}/test",
        headers=origin_headers,
        json={"text": "Try spending credits"},
    )
    assert test_attempt.status_code == 401

    # Revoking Tenant A's key immediately disables Bearer access
    async with db_session() as db:
        await db.execute(
            text(f"UPDATE {SCHEMA}.vachaspati_api_keys SET revoked_at = now() WHERE key_hash = :kh"),
            {"kh": sha256_hex(api_key_a)},
        )
        await db.commit()
    revoked_call = await client.get("/api/v1/agents", headers={"Authorization": f"Bearer {api_key_a}"})
    assert revoked_call.status_code == 401
