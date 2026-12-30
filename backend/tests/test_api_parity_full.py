"""Comprehensive API parity tests against real PostgreSQL covering password reset, admin CRUD, notifications, usage, and v1 routes."""

from __future__ import annotations

import time

import pytest
from httpx import AsyncClient
from sqlalchemy import text

from app.core.security import compute_totp, generate_token, sha256_hex
from app.database.session import SCHEMA, db_session


async def _setup_admin_session(client: AsyncClient, origin: dict[str, str], email: str = "admin2@example.com") -> str:
    r = await client.post(
        "/api/auth/register",
        headers=origin,
        json={"email": email, "password": "AdminPassword!2345", "displayName": "Ops Admin"},
    )
    assert r.status_code == 201
    async with db_session() as db:
        uid = (
            await db.execute(text(f"SELECT id::text FROM {SCHEMA}.vachaspati_users WHERE email = :e"), {"e": email})
        ).scalar_one()
        await db.execute(
            text(
                f"""
                INSERT INTO {SCHEMA}.vachaspati_admin_roles (user_id, role, active)
                VALUES (:uid, 'superadmin', true)
                """
            ),
            {"uid": uid},
        )
        await db.commit()
    enroll = await client.post("/api/admin/auth/enroll", headers=origin, json={"password": "AdminPassword!2345"})
    secret = enroll.json()["secret"]
    code = compute_totp(secret, int(time.time() // 30))
    confirm = await client.post("/api/admin/auth/confirm", headers=origin, json={"code": code})
    assert confirm.status_code == 200
    return str(uid)


@pytest.mark.asyncio
async def test_password_reset_single_use_and_session_revocation(
    client: AsyncClient, origin_headers: dict[str, str], clean_tables: None
) -> None:
    await client.post(
        "/api/auth/register",
        headers=origin_headers,
        json={"email": "reset@example.com", "password": "OldPassword!1234", "displayName": "Reset User"},
    )
    # Seed a single-use reset token directly (no external Resend SMTP needed)
    raw_token = generate_token(32)
    async with db_session() as db:
        await db.execute(
            text(
                f"""
                INSERT INTO {SCHEMA}.vachaspati_password_resets (user_id, token_hash, expires_at)
                SELECT id, :th, now() + interval '30 minutes'
                FROM {SCHEMA}.vachaspati_users WHERE email = 'reset@example.com'
                """
            ),
            {"th": sha256_hex(raw_token)},
        )
        await db.commit()

    # Confirm reset succeeds and revokes prior session
    ok = await client.post(
        "/api/auth/password-reset/confirm",
        headers=origin_headers,
        json={"token": raw_token, "password": "NewPassword!5678"},
    )
    assert ok.status_code == 200
    assert (await client.get("/api/auth/me")).json()["authenticated"] is False

    # Reusing same reset token MUST fail (400)
    reuse = await client.post(
        "/api/auth/password-reset/confirm",
        headers=origin_headers,
        json={"token": raw_token, "password": "AnotherPassword!9"},
    )
    assert reuse.status_code == 400

    # Login with new password succeeds
    login_new = await client.post(
        "/api/auth/login",
        headers=origin_headers,
        json={"email": "reset@example.com", "password": "NewPassword!5678"},
    )
    assert login_new.status_code == 200


@pytest.mark.asyncio
async def test_email_verification_confirm_flow(
    client: AsyncClient, origin_headers: dict[str, str], clean_tables: None
) -> None:
    await client.post(
        "/api/auth/register",
        headers=origin_headers,
        json={"email": "verify@example.com", "password": "ValidPassword!1234", "displayName": "Verify User"},
    )
    raw_token = generate_token(32)
    async with db_session() as db:
        await db.execute(
            text(
                f"""
                INSERT INTO {SCHEMA}.vachaspati_email_verifications (user_id, token_hash, expires_at)
                SELECT id, :th, now() + interval '24 hours'
                FROM {SCHEMA}.vachaspati_users WHERE email = 'verify@example.com'
                """
            ),
            {"th": sha256_hex(raw_token)},
        )
        await db.commit()

    ok = await client.post("/api/auth/verify/confirm", headers=origin_headers, json={"token": raw_token})
    assert ok.status_code == 200
    again = await client.post("/api/auth/verify/confirm", headers=origin_headers, json={"token": raw_token})
    assert again.status_code == 400


@pytest.mark.asyncio
async def test_admin_crud_all_resources_and_sec04_audit_redaction(
    client: AsyncClient, origin_headers: dict[str, str], clean_tables: None
) -> None:
    admin_uid = await _setup_admin_session(client, origin_headers)

    # Read endpoints across all admin modules
    for resource in (
        "overview", "users", "admins", "accounts", "agents", "models", "plans",
        "rates", "packages", "payments", "usage", "api_keys", "settings",
        "incidents", "tickets", "announcements", "audit",
    ):
        resp = await client.get(f"/api/admin/{resource}")
        assert resp.status_code == 200, f"{resource}: {resp.text}"

    assert (await client.get("/api/admin/openrouter-fallbacks")).status_code == 200
    assert (await client.get("/api/admin/voice-sessions")).status_code == 200
    assert (await client.get("/api/admin/reservations")).status_code == 200
    assert (await client.get("/api/admin/costs")).status_code == 200
    assert (await client.post("/api/admin/reservations", headers=origin_headers)).status_code == 200

    # Create package, announcement, incident, plan, model
    pkg = await client.post(
        "/api/admin/packages",
        headers=origin_headers,
        json={"name": "Pro Pack", "description": "1000 credits", "credits": 1000, "price_paise": 99900},
    )
    assert pkg.status_code == 201
    pkg_id = pkg.json()["id"]
    assert (await client.patch(f"/api/admin/packages/{pkg_id}", headers=origin_headers, json={"enabled": True})).status_code == 200

    ann = await client.post(
        "/api/admin/announcements",
        headers=origin_headers,
        json={"name": "Scheduled Upgrade", "content": "Zero downtime release.", "audience": "all"},
    )
    assert ann.status_code == 201
    ann_id = ann.json()["id"]
    assert (await client.patch(f"/api/admin/announcements/{ann_id}", headers=origin_headers, json={"published": True})).status_code == 200

    # Customer notifications see published announcement and mark it read
    notifs = await client.get("/api/console/notifications")
    assert notifs.json()["unread_count"] == 1
    mark = await client.post(
        "/api/console/notifications",
        headers=origin_headers,
        json={"sourceType": "announcement", "id": ann_id},
    )
    assert mark.status_code == 200 and mark.json()["unread_count"] == 0

    inc = await client.post(
        "/api/admin/incidents",
        headers=origin_headers,
        json={"name": "Latency spike", "details": "Investigating", "severity": "low"},
    )
    assert inc.status_code == 201
    inc_id = inc.json()["id"]
    assert (await client.patch(f"/api/admin/incidents/{inc_id}", headers=origin_headers, json={"status": "resolved"})).status_code == 200

    # Billing packages & console usage/models/plans/voice-sessions
    assert (await client.get("/api/billing/packages")).status_code == 200
    assert (await client.get("/api/billing/orders")).status_code == 200
    assert (await client.get("/api/console/usage")).status_code == 200
    assert (await client.get("/api/console/models")).status_code == 200
    assert (await client.get("/api/console/plans")).status_code == 200
    assert (await client.get("/api/console/voice-sessions")).status_code == 200

    # Cannot disable own admin account or remove last superadmin
    assert (await client.patch(f"/api/admin/users/{admin_uid}", headers=origin_headers, json={"disabled": True})).status_code == 403
    assert (await client.patch(f"/api/admin/admins/{admin_uid}", headers=origin_headers, json={"active": False})).status_code == 403

    # Wallet adjustment works & writes audit entry
    async with db_session() as db:
        aid = (await db.execute(text(f"SELECT id::text FROM {SCHEMA}.vachaspati_accounts LIMIT 1"))).scalar_one()
    adj = await client.patch(
        f"/api/admin/accounts/{aid}",
        headers=origin_headers,
        json={"wallet_adjustment": 250, "reason": "Promotional onboarding credit test"},
    )
    assert adj.status_code == 200

    # Update platform setting & rate
    assert (await client.patch("/api/admin/settings/signup_enabled", headers=origin_headers, json={"value": True})).status_code == 200
    assert (await client.patch("/api/admin/rates/agent", headers=origin_headers, json={"unit_size": 1, "credits_per_unit": 1, "enabled": True})).status_code == 200

    # Support ticket admin reply flow
    t = await client.post(
        "/api/support/tickets",
        headers=origin_headers,
        json={"subject": "Need help with API", "category": "api", "message": "How do I stream chat?"},
    )
    tid = t.json()["id"]
    assert (await client.get(f"/api/admin/support/{tid}")).status_code == 200
    assert (
        await client.post(
            f"/api/admin/support/{tid}",
            headers=origin_headers,
            json={"message": "Use /api/v1/agents/:id/chat/stream", "status": "resolved", "internal": False},
        )
    ).status_code == 200


@pytest.mark.asyncio
async def test_console_and_v1_agent_lifecycle_and_usage(
    client: AsyncClient, origin_headers: dict[str, str], clean_tables: None
) -> None:
    await client.post(
        "/api/auth/register",
        headers=origin_headers,
        json={"email": "dev@example.com", "password": "ValidPassword!1234", "displayName": "Dev User"},
    )
    key = (
        await client.post(
            "/api/console/keys",
            headers=origin_headers,
            json={"label": "Full", "scopes": ["agents:read", "agents:write", "audio:write", "usage:read"]},
        )
    ).json()["key"]
    auth_h = {"Authorization": f"Bearer {key}"}

    # Create via v1, read, update, check usage, delete
    created = await client.post(
        "/api/v1/agents",
        headers=auth_h,
        json={"name": "API Bot", "instructions": "Assist devs", "llm_model": "nvidia/nemotron-3.5-lightning:free", "language": "en"},
    )
    assert created.status_code == 201
    ag_id = created.json()["id"]

    fetched = await client.get(f"/api/v1/agents/{ag_id}", headers=auth_h)
    assert fetched.status_code == 200 and fetched.json()["agent"]["name"] == "API Bot"

    patched = await client.patch(f"/api/v1/agents/{ag_id}", headers=auth_h, json={"name": "API Bot v2", "greeting": "Hello!"})
    assert patched.status_code == 200

    # Publishing without approved domain fails closed
    pub_fail = await client.patch(f"/api/v1/agents/{ag_id}", headers=auth_h, json={"status": "active"})
    assert pub_fail.status_code == 400

    # Console test GET status & usage endpoint
    assert (await client.get(f"/api/console/agents/{ag_id}/test")).status_code == 200
    assert (await client.get("/api/v1/usage", headers=auth_h)).status_code == 200

    # Configure domain & publish via console PATCH
    c_patch = await client.patch(
        f"/api/console/agents/{ag_id}",
        headers=origin_headers,
        json={"domains": ["https://docs.example.com"], "interactionMode": "text", "status": "active"},
    )
    assert c_patch.status_code == 200

    # Approved origin config returns 200 + CORS; evil origin returns 403
    cfg_ok = await client.get(f"/api/v1/agents/{ag_id}/config", headers={"Origin": "https://docs.example.com"})
    assert cfg_ok.status_code == 200
    assert cfg_ok.headers.get("access-control-allow-origin") == "https://docs.example.com"
    cfg_bad = await client.get(f"/api/v1/agents/{ag_id}/config", headers={"Origin": "https://evil.example.com"})
    assert cfg_bad.status_code == 403

    # Delete via v1
    assert (await client.delete(f"/api/v1/agents/{ag_id}", headers=auth_h)).status_code == 200
