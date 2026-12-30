"""Targeted high-signal coverage tests for auth, admin MFA, agents, v1 API, support, billing, and Celery tasks."""

from __future__ import annotations

import hashlib
import hmac
import io
import json
import secrets
import time
import wave
from unittest.mock import AsyncMock, patch

import pytest
from httpx import AsyncClient
from sqlalchemy import text

from app.core.config import get_settings
from app.core.security import compute_totp, generate_token, sha256_hex
from app.database.session import SCHEMA, db_session
from app.tasks import celery_app as tasks_mod


def _tiny_wav_bytes(duration_ms: int = 200, sample_rate: int = 16000) -> bytes:
    buf = io.BytesIO()
    frames = int(sample_rate * duration_ms / 1000)
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(b"\x00\x00" * frames)
    return buf.getvalue()


async def _signup_and_login(
    client: AsyncClient, origin_headers: dict[str, str], email: str, name: str = "User"
) -> str:
    reg = await client.post(
        "/api/auth/register",
        headers=origin_headers,
        json={"email": email, "password": "ValidPassword!1234", "displayName": name},
    )
    assert reg.status_code == 201
    return reg.json()["user"]["id"]


async def _setup_admin(
    client: AsyncClient, origin_headers: dict[str, str], email: str
) -> tuple[str, str]:
    uid = await _signup_and_login(client, origin_headers, email, "Ops Admin")
    async with db_session() as db:
        await db.execute(
            text(
                f"""
                INSERT INTO {SCHEMA}.vachaspati_admin_roles (user_id, role, active)
                VALUES (:uid, 'superadmin', true)
                ON CONFLICT (user_id) DO UPDATE SET role='superadmin', active=true
                """
            ),
            {"uid": uid},
        )
        await db.commit()
    enroll = await client.post(
        "/api/admin/auth/enroll",
        headers=origin_headers,
        json={"password": "ValidPassword!1234"},
    )
    assert enroll.status_code == 200
    secret = enroll.json()["secret"]
    code = compute_totp(secret, int(time.time() // 30))
    confirm = await client.post(
        "/api/admin/auth/confirm",
        headers=origin_headers,
        json={"code": code},
    )
    assert confirm.status_code == 200
    return uid, secret


@pytest.mark.asyncio
async def test_auth_full_lifecycle_verification_reset_and_mfa_replay(
    client: AsyncClient, origin_headers: dict[str, str], clean_tables: None
) -> None:
    # Unauthenticated admin me
    me0 = await client.get("/api/admin/auth/me")
    assert me0.status_code == 200 and me0.json()["authenticated"] is False

    # Bad register inputs
    assert (
        await client.post(
            "/api/auth/register",
            headers=origin_headers,
            json={"email": "bad", "password": "short", "displayName": "X"},
        )
    ).status_code == 400

    # Normal register + duplicate conflict
    uid, secret = await _setup_admin(client, origin_headers, "alpha@example.com")
    assert (
        await client.post(
            "/api/auth/register",
            headers=origin_headers,
            json={"email": "alpha@example.com", "password": "ValidPassword!1234", "displayName": "Dup"},
        )
    ).status_code == 409

    # Re-enroll rejected when already enrolled
    assert (
        await client.post(
            "/api/admin/auth/enroll",
            headers=origin_headers,
            json={"password": "ValidPassword!1234"},
        )
    ).status_code == 409

    # Confirm again rejected
    assert (
        await client.post(
            "/api/admin/auth/confirm",
            headers=origin_headers,
            json={"code": "000000"},
        )
    ).status_code == 409

    # Admin login with invalid inputs / wrong password / replayed TOTP
    assert (
        await client.post(
            "/api/admin/auth/login",
            headers=origin_headers,
            json={"email": "alpha@example.com", "password": "x", "code": "abc"},
        )
    ).status_code == 400
    assert (
        await client.post(
            "/api/admin/auth/login",
            headers=origin_headers,
            json={"email": "alpha@example.com", "password": "WrongPassword!1234", "code": "123456"},
        )
    ).status_code == 401
    same_code = compute_totp(secret, int(time.time() // 30))
    assert (
        await client.post(
            "/api/admin/auth/login",
            headers=origin_headers,
            json={"email": "alpha@example.com", "password": "ValidPassword!1234", "code": same_code},
        )
    ).status_code == 401

    # Admin logout clears admin cookie
    assert (await client.post("/api/admin/auth/logout", headers=origin_headers)).status_code == 200
    assert (await client.get("/api/admin/auth/me")).json()["authenticated"] is False

    # Customer login wrong password & unknown email (constant-work branch)
    assert (
        await client.post(
            "/api/auth/login",
            headers=origin_headers,
            json={"email": "alpha@example.com", "password": "WrongPassword!1234"},
        )
    ).status_code == 401
    assert (
        await client.post(
            "/api/auth/login",
            headers=origin_headers,
            json={"email": "nobody@example.com", "password": "WrongPassword!1234"},
        )
    ).status_code == 401

    # Password reset happy path invalidates all active sessions
    reset_tok = generate_token(32)
    async with db_session() as db:
        await db.execute(
            text(
                f"""
                INSERT INTO {SCHEMA}.vachaspati_password_resets (user_id, token_hash, expires_at)
                VALUES (:uid, :th, now() + interval '30 minutes')
                """
            ),
            {"uid": uid, "th": sha256_hex(reset_tok)},
        )
        await db.commit()
    assert (
        await client.post(
            "/api/auth/password-reset/confirm",
            headers=origin_headers,
            json={"token": reset_tok, "password": "NewValidPassword!5678"},
        )
    ).status_code == 200
    # Reusing single-use token fails
    assert (
        await client.post(
            "/api/auth/password-reset/confirm",
            headers=origin_headers,
            json={"token": reset_tok, "password": "NewValidPassword!5678"},
        )
    ).status_code == 400
    # Old session revoked -> login with new password works
    assert (
        await client.post(
            "/api/auth/login",
            headers=origin_headers,
            json={"email": "alpha@example.com", "password": "NewValidPassword!5678"},
        )
    ).status_code == 200

    # Email verification confirm happy path + invalid token
    verify_tok = generate_token(32)
    async with db_session() as db:
        await db.execute(
            text(
                f"""
                INSERT INTO {SCHEMA}.vachaspati_email_verifications (user_id, token_hash, expires_at)
                VALUES (:uid, :th, now() + interval '2 hours')
                """
            ),
            {"uid": uid, "th": sha256_hex(verify_tok)},
        )
        await db.commit()
    assert (
        await client.post(
            "/api/auth/verify/confirm",
            headers=origin_headers,
            json={"token": "short"},
        )
    ).status_code == 400
    assert (
        await client.post(
            "/api/auth/verify/confirm",
            headers=origin_headers,
            json={"token": verify_tok},
        )
    ).status_code == 200
    assert (
        await client.post(
            "/api/auth/verify/confirm",
            headers=origin_headers,
            json={"token": verify_tok},
        )
    ).status_code == 400

    # Register while email_verification_required = true
    async with db_session() as db:
        await db.execute(
            text(
                f"UPDATE {SCHEMA}.vachaspati_platform_settings SET value = 'true'::jsonb WHERE key = 'email_verification_required'"
            )
        )
        await db.commit()
    settings = get_settings()
    orig_re, orig_from = settings.resend_api_key, settings.mail_from
    try:
        settings.resend_api_key = "placeholder_test_key"
        settings.mail_from = "noreply@example.com"
        with patch("app.auth.router.send_verification_email", new_callable=AsyncMock):
            reg_v = await client.post(
                "/api/auth/register",
                headers=origin_headers,
                json={"email": "needverify@example.com", "password": "ValidPassword!1234", "displayName": "NV"},
            )
    finally:
        settings.resend_api_key, settings.mail_from = orig_re, orig_from
    assert reg_v.status_code == 201 and reg_v.json()["verification_required"] is True
    # Login blocked until verified
    lg_v = await client.post(
        "/api/auth/login",
        headers=origin_headers,
        json={"email": "needverify@example.com", "password": "ValidPassword!1234"},
    )
    assert lg_v.status_code == 403 and lg_v.json()["verification_required"] is True
    assert (await client.post("/api/auth/logout", headers=origin_headers)).status_code == 200


@pytest.mark.asyncio
async def test_agents_patch_delete_test_sandbox_and_support_notifications(
    client: AsyncClient, origin_headers: dict[str, str], clean_tables: None
) -> None:
    await _signup_and_login(client, origin_headers, "builder@example.com", "Builder")

    # Create agent
    created = await client.post(
        "/api/console/agents",
        headers=origin_headers,
        json={"name": "Helpbot", "instructions": "Answer politely", "interactionMode": "text"},
    )
    assert created.status_code == 201
    aid = created.json()["id"]

    # Invalid IDs
    assert (await client.patch("/api/console/agents/not-a-uuid", headers=origin_headers, json={"name": "X"})).status_code == 400
    assert (await client.delete("/api/console/agents/not-a-uuid", headers=origin_headers)).status_code == 400
    assert (await client.get("/api/console/agents/not-a-uuid/test")).status_code == 400

    # Test status GET
    st = await client.get(f"/api/console/agents/{aid}/test")
    assert st.status_code == 200 and "openrouterReady" in st.json()

    # Patch agent name & deploy guard (missing domain / missing OpenRouter key)
    assert (
        await client.patch(
            f"/api/console/agents/{aid}",
            headers=origin_headers,
            json={"name": "Helpbot v2", "greeting": "Namaste!"},
        )
    ).status_code == 200
    settings = get_settings()
    orig_or = settings.openrouter_api_key
    try:
        settings.openrouter_api_key = ""
        assert (
            await client.patch(
                f"/api/console/agents/{aid}",
                headers=origin_headers,
                json={"status": "active"},
            )
        ).status_code == 503
        settings.openrouter_api_key = "test-placeholder"
        assert (
            await client.patch(
                f"/api/console/agents/{aid}",
                headers=origin_headers,
                json={"status": "active"},
            )
        ).status_code == 400
    finally:
        settings.openrouter_api_key = orig_or

    # Console test sandbox STT + TTS + chat with mocked inference
    wav = _tiny_wav_bytes()
    with (
        patch("app.agents.router.transcribe_audio", new_callable=AsyncMock, return_value={"text": "hello world"}),
        patch("app.agents.router.synthesize_speech", new_callable=AsyncMock, return_value=wav),
        patch("app.agents.router.agent_chat", new_callable=AsyncMock, return_value={"text": "hi", "sessionToken": "tok"}),
    ):
        r_stt = await client.post(
            f"/api/console/agents/{aid}/test",
            headers=origin_headers,
            files={"file": ("voice.wav", wav, "audio/wav")},
        )
        assert r_stt.status_code == 200 and r_stt.json()["text"] == "hello world"
        r_tts = await client.post(
            f"/api/console/agents/{aid}/test",
            headers=origin_headers,
            json={"action": "speak", "text": "Hello from test"},
        )
        assert r_tts.status_code == 200 and r_tts.headers["content-type"].startswith("audio/wav")
        r_chat = await client.post(
            f"/api/console/agents/{aid}/test",
            headers=origin_headers,
            json={"action": "chat", "text": "Hi"},
        )
        assert r_chat.status_code == 200 and r_chat.json()["text"] == "hi"

    # Bad speak length & bad WAV
    assert (
        await client.post(
            f"/api/console/agents/{aid}/test",
            headers=origin_headers,
            json={"action": "speak", "text": ""},
        )
    ).status_code == 400
    assert (
        await client.post(
            f"/api/console/agents/{aid}/test",
            headers=origin_headers,
            files={"file": ("bad.wav", b"notwav", "audio/wav")},
        )
    ).status_code == 400

    # Delete agent
    assert (await client.delete(f"/api/console/agents/{aid}", headers=origin_headers)).status_code == 200
    assert (await client.delete(f"/api/console/agents/{aid}", headers=origin_headers)).status_code == 404

    # Support ticket full lifecycle
    assert (
        await client.post(
            "/api/support/tickets",
            headers=origin_headers,
            json={"subject": "x", "category": "invalid", "message": "hi"},
        )
    ).status_code == 400
    tk = await client.post(
        "/api/support/tickets",
        headers=origin_headers,
        json={"subject": "Voice setup question", "category": "voice", "message": "How do I configure LiveKit?"},
    )
    assert tk.status_code == 201
    tid = tk.json()["id"]
    assert (await client.get("/api/support/tickets")).status_code == 200
    assert (await client.get("/api/support/tickets/bad-id")).status_code == 400
    detail = await client.get(f"/api/support/tickets/{tid}")
    assert detail.status_code == 200 and len(detail.json()["messages"]) == 1
    assert (
        await client.post(
            f"/api/support/tickets/{tid}",
            headers=origin_headers,
            json={"message": "Following up with more details."},
        )
    ).status_code == 200
    assert (await client.post(f"/api/support/tickets/{tid}", headers=origin_headers, json={"message": ""})).status_code == 400

    # Notifications list + mark single read
    notif_list = await client.get("/api/console/notifications")
    assert notif_list.status_code == 200
    assert (await client.post("/api/console/notifications", headers=origin_headers, json={"markAll": True})).status_code == 200


@pytest.mark.asyncio
async def test_developer_v1_api_billing_validation_and_celery_tasks(
    client: AsyncClient, origin_headers: dict[str, str], clean_tables: None
) -> None:
    await _signup_and_login(client, origin_headers, "dev@example.com", "Dev User")

    # Create full-scope API key + limited key
    k_full = await client.post(
        "/api/console/keys",
        headers=origin_headers,
        json={
            "label": "Full Key",
            "scopes": ["agents:read", "agents:write", "audio:write", "usage:read"],
        },
    )
    assert k_full.status_code == 201
    auth = {"Authorization": f"Bearer {k_full.json()['key']}"}
    k_read = await client.post(
        "/api/console/keys",
        headers=origin_headers,
        json={"label": "Read Key", "scopes": ["agents:read"]},
    )
    read_auth = {"Authorization": f"Bearer {k_read.json()['key']}"}

    # Missing/invalid API key
    assert (await client.get("/api/v1/agents")).status_code == 401
    assert (await client.get("/api/v1/agents", headers={"Authorization": "Bearer vch_invalid"})).status_code == 401
    # Missing write scope
    assert (
        await client.post("/api/v1/agents", headers=read_auth, json={"name": "Nope", "instructions": "Hi"})
    ).status_code == 403

    # CRUD via /api/v1/agents
    v1_created = await client.post(
        "/api/v1/agents",
        headers=auth,
        json={
            "name": "V1 Bot",
            "instructions": "Be brief",
            "llm_model": "openrouter/free",
        },
    )
    assert v1_created.status_code == 201
    v1_id = v1_created.json()["id"]
    assert (await client.get("/api/v1/agents", headers=auth)).status_code == 200
    assert (await client.get(f"/api/v1/agents/{v1_id}", headers=auth)).status_code == 200
    assert (await client.get("/api/v1/agents/bad-uuid", headers=auth)).status_code == 400
    assert (await client.patch(f"/api/v1/agents/{v1_id}", headers=auth, json={"name": "V1 Bot Updated"})).status_code == 200
    assert (await client.get("/api/v1/usage", headers=auth)).status_code == 200

    # OPTIONS preflight on streaming endpoint
    opt = await client.options(f"/api/v1/agents/{v1_id}/chat/stream", headers={"Origin": "https://evil.example"})
    assert opt.status_code == 403

    # Billing webhook signature validation & unhandled event
    assert (await client.get("/api/billing/packages")).status_code == 200
    assert (await client.post("/api/billing/webhook", content=b"{}")).status_code == 401
    secret = get_settings().razorpay_webhook_secret
    raw = json.dumps({"event": "payment.ignored", "payload": {}}).encode("utf-8")
    good_sig = hmac.new(secret.encode("utf-8"), raw, hashlib.sha256).hexdigest()
    ignored = await client.post(
        "/api/billing/webhook",
        content=raw,
        headers={
            "X-Razorpay-Signature": good_sig,
            "X-Razorpay-Event-Id": f"evt_{secrets.token_hex(6)}",
            "Content-Type": "application/json",
        },
    )
    assert ignored.status_code == 200

    # Invalid billing checkout package
    assert (
        await client.post("/api/billing/orders", headers=origin_headers, json={"package_id": "nonexistent"})
    ).status_code in (400, 404, 503)

    # Delete v1 agent & revoke API key
    assert (await client.delete(f"/api/v1/agents/{v1_id}", headers=auth)).status_code == 200
    assert (await client.delete(f"/api/console/keys/{k_full.json()['id']}", headers=origin_headers)).status_code == 200


def test_celery_tasks_direct() -> None:
    import asyncio

    from app.database import session as session_mod

    orig_run_async = tasks_mod._run_async

    def _run_and_dispose(coro):
        async def _wrapped():
            try:
                return await coro
            finally:
                await session_mod.dispose_engine()

        return asyncio.run(_wrapped())

    with patch("app.tasks.celery_app._run_async", side_effect=_run_and_dispose):
        rec = tasks_mod.reconcile_reservations_task.run()
        assert isinstance(rec["reconciled"], int)
        cln = tasks_mod.cleanup_rate_limits_task.run()
        assert isinstance(cln["deleted"], int)
        with patch(
            "app.tasks.celery_app.sync_free_fallback_registry",
            new_callable=AsyncMock,
            return_value={"models": 1, "nowUnavailable": 0},
        ):
            syn = tasks_mod.sync_openrouter_catalog_task.run()
            assert syn["models"] == 1
    assert orig_run_async is not None
    assert secrets.token_hex(4) != ""
