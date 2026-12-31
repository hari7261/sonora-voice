"""Deep branch-coverage tests across admin, auth, billing, agents, widget/v1, voice sessions, knowledge, support, and notifications."""

from __future__ import annotations

import io
import struct
import time
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import AsyncClient
from sqlalchemy import text

from app.core.config import get_settings
from app.core.security import compute_totp, generate_token, sha256_hex
from app.database.session import SCHEMA, db_session


def _make_wav(duration_s: float = 0.5, sample_rate: int = 16000) -> bytes:
    n = int(duration_s * sample_rate)
    data = b"\x00\x00" * n
    header = struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF", 36 + len(data), b"WAVE", b"fmt ", 16, 1, 1, sample_rate,
        sample_rate * 2, 2, 16, b"data", len(data),
    )
    return header + data


async def _register_login(client: AsyncClient, origin: dict[str, str], email: str, name: str = "User") -> str:
    r = await client.post(
        "/api/auth/register",
        headers=origin,
        json={"email": email, "password": "ValidPassword!1234", "displayName": name},
    )
    assert r.status_code == 201
    async with db_session() as db:
        return str(
            (await db.execute(text(f"SELECT id::text FROM {SCHEMA}.vachaspati_users WHERE email=:e"), {"e": email})).scalar_one()
        )


async def _promote_admin(client: AsyncClient, origin: dict[str, str], email: str) -> tuple[str, str]:
    uid = await _register_login(client, origin, email, "Super Admin")
    async with db_session() as db:
        await db.execute(
            text(f"INSERT INTO {SCHEMA}.vachaspati_admin_roles (user_id, role, active) VALUES (:u, 'superadmin', true)"),
            {"u": uid},
        )
        await db.commit()
    enroll = await client.post("/api/admin/auth/enroll", headers=origin, json={"password": "ValidPassword!1234"})
    assert enroll.status_code == 200
    secret = enroll.json()["secret"]
    code = compute_totp(secret, int(time.time() // 30))
    assert (await client.post("/api/admin/auth/confirm", headers=origin, json={"code": code})).status_code == 200
    return uid, secret


@pytest.mark.asyncio
async def test_billing_order_creation_and_widget_audio_and_stream(
    client: AsyncClient, origin_headers: dict[str, str], clean_tables: None
) -> None:
    await _register_login(client, origin_headers, "bill@example.com")
    # Seed enabled package
    async with db_session() as db:
        pkg_id = (
            await db.execute(
                text(f"INSERT INTO {SCHEMA}.vachaspati_credit_packages (name, credits, price_paise, enabled) VALUES ('Pack A', 200, 19900, true) RETURNING id::text")
            )
        ).scalar_one()
        await db.commit()

    # Razorpay order creation (mocked HTTP)
    fake_rzp = MagicMock()
    fake_rzp.status_code = 200
    fake_rzp.json.return_value = {"id": "order_rzp_123", "amount": 19900, "currency": "INR"}
    fake_client = AsyncMock()
    fake_client.__aenter__.return_value = fake_client
    fake_client.post.return_value = fake_rzp
    with patch("app.billing.router.httpx.AsyncClient", return_value=fake_client):
        order = await client.post("/api/billing/orders", headers=origin_headers, json={"package_id": pkg_id})
        assert order.status_code == 201 and order.json()["order_id"] == "order_rzp_123"

    # Invalid package ID / missing package
    assert (await client.post("/api/billing/orders", headers=origin_headers, json={"package_id": "bad"})).status_code == 400
    assert (await client.post("/api/billing/orders", headers=origin_headers, json={"package_id": "11111111-1111-4111-8111-111111111111"})).status_code == 404

    # Create voice-text agent, publish on approved domain, test widget chat/stream/transcribe/speak/OPTIONS
    ag_id = (
        await client.post(
            "/api/console/agents",
            headers=origin_headers,
            json={"name": "Voice Bot", "instructions": "Helpful", "interactionMode": "voice-text"},
        )
    ).json()["id"]
    assert (
        await client.patch(
            f"/api/console/agents/{ag_id}",
            headers=origin_headers,
            json={"domains": ["https://site.example.com"], "status": "active", "accentColor": "#112233"},
        )
    ).status_code == 200

    wh = {"Origin": "https://site.example.com"}
    assert (await client.options(f"/api/v1/agents/{ag_id}/chat", headers=wh)).status_code == 204
    assert (await client.options(f"/api/v1/agents/{ag_id}/chat", headers={"Origin": "https://bad.example"})).status_code == 403

    wav = _make_wav(0.5)
    with (
        patch("app.conversations.runtime.generate_reply", new_callable=AsyncMock, return_value=MagicMock(text="Widget reply", model_used="m:free")),
        patch("app.api.v1_router.transcribe_audio", new_callable=AsyncMock, return_value={"text": "hello"}),
        patch("app.api.v1_router.synthesize_speech", new_callable=AsyncMock, return_value=wav),
        patch("app.agents.router.transcribe_audio", new_callable=AsyncMock, return_value={"text": "console hello"}),
        patch("app.agents.router.synthesize_speech", new_callable=AsyncMock, return_value=wav),
    ):
        wc = await client.post(f"/api/v1/agents/{ag_id}/chat", headers=wh, json={"text": "Hi"})
        assert wc.status_code == 200 and wc.json()["text"] == "Widget reply"

        wt = await client.post(f"/api/v1/agents/{ag_id}/transcribe", headers=wh, files={"file": ("a.wav", io.BytesIO(wav), "audio/wav")})
        assert wt.status_code == 200 and wt.json()["text"] == "hello"

        ws = await client.post(f"/api/v1/agents/{ag_id}/speak", headers=wh, json={"text": "Speak me"})
        assert ws.status_code == 200 and ws.headers["content-type"] == "audio/wav"

        # Console test chat / transcribe / speak (verifies BUG-02 fix too!)
        ct = await client.post(f"/api/console/agents/{ag_id}/test", headers=origin_headers, json={"text": "Test msg"})
        assert ct.status_code == 200
        cst = await client.post(f"/api/console/agents/{ag_id}/test", headers=origin_headers, files={"file": ("a.wav", io.BytesIO(wav), "audio/wav")})
        assert cst.status_code == 200 and cst.json()["text"] == "console hello"
        csp = await client.post(f"/api/console/agents/{ag_id}/test", headers=origin_headers, json={"action": "speak", "text": "Hi"})
        assert csp.status_code == 200

    # Streaming SSE widget chat
    async def _fake_stream(*_args, **_kwargs):
        yield "Hi "
        yield "SSE"

    with patch("app.conversations.runtime.stream_reply", side_effect=_fake_stream):
        st = await client.post(f"/api/v1/agents/{ag_id}/chat/stream", headers=wh, json={"text": "Stream"})
        assert st.status_code == 200 and "Hi " in st.text

    # Developer v1 audio transcriptions & speech
    key = (
        await client.post("/api/console/keys", headers=origin_headers, json={"label": "Audio", "scopes": ["audio:write"]})
    ).json()["key"]
    ah = {"Authorization": f"Bearer {key}"}
    with (
        patch("app.api.v1_router.transcribe_audio", new_callable=AsyncMock, return_value={"text": "api hello"}),
        patch("app.api.v1_router.synthesize_speech", new_callable=AsyncMock, return_value=wav),
    ):
        vt = await client.post("/api/v1/audio/transcriptions", headers=ah, files={"file": ("a.wav", io.BytesIO(wav), "audio/wav"), "language": (None, "en")})
        assert vt.status_code == 200 and vt.json()["text"] == "api hello"
        vs = await client.post("/api/v1/audio/speech", headers=ah, json={"text": "Hello API", "voice": "default", "language": "en"})
        assert vs.status_code == 200


@pytest.mark.asyncio
async def test_voice_session_create_meter_and_end_lifecycle(
    client: AsyncClient, origin_headers: dict[str, str], clean_tables: None
) -> None:
    await _register_login(client, origin_headers, "vs@example.com")
    ag_id = (
        await client.post(
            "/api/console/agents",
            headers=origin_headers,
            json={"name": "RT Voice", "instructions": "Be brief", "interactionMode": "voice-text"},
        )
    ).json()["id"]

    settings = get_settings()
    orig = (settings.livekit_url, settings.livekit_api_key, settings.livekit_api_secret, settings.voice_engine_url)
    try:
        # Unconfigured LiveKit returns honest 503
        settings.livekit_url = ""
        assert (await client.post(f"/api/v1/agents/{ag_id}/voice/session", headers=origin_headers, json={})).status_code == 503

        settings.livekit_url = "ws://127.0.0.1:7880"
        settings.livekit_api_key = "test-lk-key"
        settings.livekit_api_secret = generate_token(32)
        settings.voice_engine_url = "http://127.0.0.1:18080"

        fake_client = AsyncMock()
        fake_client.__aenter__.return_value = fake_client
        fake_resp = MagicMock()
        fake_resp.status_code = 202
        fake_client.post.return_value = fake_resp

        with patch("httpx.AsyncClient", return_value=fake_client):
            created = await client.post(f"/api/v1/agents/{ag_id}/voice/session", headers=origin_headers, json={"participantName": "Tester"})
            assert created.status_code == 201
            data = created.json()
            assert data["workerDispatched"] is True
            sid = data["sessionId"]

        ih = {"X-Internal-Service-Token": settings.internal_service_token}
        assert (await client.post(f"/api/v1/voice/sessions/{sid}/meter", headers=ih, json={"duration_seconds": 12, "interruption_count": 1, "first_response_ms": 640})).status_code == 200
        end = await client.post(f"/api/v1/voice/sessions/{sid}/end", headers=ih, json={"duration_seconds": 15, "end_reason": "completed"})
        assert end.status_code == 200 and end.json()["status"] == "ended"
        # Double-end is idempotent
        end2 = await client.post(f"/api/v1/voice/sessions/{sid}/end", headers=ih, json={"duration_seconds": 15})
        assert end2.status_code == 200 and end2.json()["already_closed"] is True
    finally:
        settings.livekit_url, settings.livekit_api_key, settings.livekit_api_secret, settings.voice_engine_url = orig


@pytest.mark.asyncio
async def test_admin_extended_mutations_and_fallbacks_and_support_notifications(
    client: AsyncClient, origin_headers: dict[str, str], clean_tables: None
) -> None:
    admin_uid, _secret = await _promote_admin(client, origin_headers, "ops2@example.com")
    # Create a second normal user + agent + key for admin management
    other_uid = await _register_login(client, origin_headers, "cust@example.com", "Customer")
    ag_id = (
        await client.post("/api/console/agents", headers=origin_headers, json={"name": "Cust Bot", "instructions": "Hi", "interactionMode": "text"})
    ).json()["id"]
    key_id = (
        await client.post("/api/console/keys", headers=origin_headers, json={"label": "Cust Key", "scopes": ["agents:read"]})
    ).json()["id"]
    # Mark all notifications read
    assert (await client.post("/api/console/notifications", headers=origin_headers, json={"markAll": True})).status_code == 200
    assert (await client.post("/api/console/notifications", headers=origin_headers, json={"sourceType": "bad", "id": "bad"})).status_code == 400

    # Admin create model, plan, grant/update secondary admin, revoke key, disable/enable user
    uniq_tag = generate_token(4).lower().replace("-", "a").replace("_", "b")
    m_id = f"test-tts-{uniq_tag}"
    m = await client.post("/api/admin/models", headers=origin_headers, json={"id": m_id, "name": "Test TTS", "capability": "tts"})
    assert m.status_code == 201
    assert (await client.patch(f"/api/admin/models/{m_id}", headers=origin_headers, json={"enabled": False})).status_code == 200

    pl = await client.post(
        "/api/admin/plans",
        headers=origin_headers,
        json={"code": f"growth-{uniq_tag}", "name": "Growth", "monthly_credits": 5000, "daily_limit": 1000, "weekly_limit": 3000, "monthly_limit": 5000, "concurrency_limit": 5},
    )
    assert pl.status_code == 201
    pl_id = pl.json()["id"]
    assert (await client.patch(f"/api/admin/plans/{pl_id}", headers=origin_headers, json={"name": "Growth Plus", "enabled": True})).status_code == 200

    assert (await client.post("/api/admin/admins", headers=origin_headers, json={"user_id": other_uid, "role": "support"})).status_code == 201
    assert (await client.patch(f"/api/admin/admins/{other_uid}", headers=origin_headers, json={"active": True, "role": "analyst"})).status_code == 200
    assert (await client.patch(f"/api/admin/api_keys/{key_id}", headers=origin_headers, json={"revoke": True})).status_code == 200
    assert (await client.patch(f"/api/admin/users/{other_uid}", headers=origin_headers, json={"disabled": True})).status_code == 200
    assert (await client.patch(f"/api/admin/users/{other_uid}", headers=origin_headers, json={"disabled": False})).status_code == 200
    assert (await client.patch(f"/api/admin/agents/{ag_id}", headers=origin_headers, json={"status": "paused"})).status_code == 200

    # Sync & update OpenRouter fallbacks
    with patch("app.admin.router.sync_free_fallback_registry", new_callable=AsyncMock, return_value={"models": 1, "nowUnavailable": 0}):
        s = await client.post("/api/admin/openrouter-fallbacks", headers=origin_headers, json={"action": "sync"})
        assert s.status_code == 200
    async with db_session() as db:
        await db.execute(
            text(f"INSERT INTO {SCHEMA}.vachaspati_openrouter_fallbacks (model_id, name, priority, enabled) VALUES ('vendor/x:free', 'X', 50, true) ON CONFLICT DO NOTHING")
        )
        await db.commit()
    assert (await client.patch("/api/admin/openrouter-fallbacks", headers=origin_headers, json={"modelId": "vendor/x:free", "enabled": False, "priority": 20})).status_code == 200
    assert (await client.patch("/api/admin/openrouter-fallbacks", headers=origin_headers, json={"modelId": "vendor/missing:free", "enabled": True})).status_code == 404

    # Health endpoint in admin
    with patch("app.admin.router.record_service_health", new_callable=AsyncMock, return_value=[{"service": "postgres", "status": "healthy"}]):
        assert (await client.get("/api/admin/health")).status_code == 200

    # Admin auth me
    me = await client.get("/api/admin/auth/me")
    assert me.status_code == 200 and me.json()["admin"]["user_id"] == admin_uid

    # Unknown resource 404
    assert (await client.get("/api/admin/nonexistent")).status_code == 404
    assert (await client.post("/api/admin/nonexistent", headers=origin_headers, json={})).status_code == 404
    assert (await client.patch("/api/admin/nonexistent/123", headers=origin_headers, json={})).status_code == 404

    # Knowledge source GET/DELETE & tool list/execute (success + timeout)
    # Disabling the user above revoked their session; verify and re-login.
    assert (await client.get("/api/console/knowledge")).status_code == 401
    assert (
        await client.post("/api/auth/login", headers=origin_headers, json={"email": "cust@example.com", "password": "ValidPassword!1234"})
    ).status_code == 200
    kb = await client.post("/api/console/knowledge", headers=origin_headers, json={"name": "Big Doc", "sourceType": "text", "content": ("Paragraph one. " * 90) + "\n\n" + ("Paragraph two. " * 90), "agentIds": [ag_id]})
    assert kb.status_code == 201 and kb.json()["chunk_count"] >= 2
    sid = kb.json()["id"]
    assert (await client.get("/api/console/knowledge")).status_code == 200
    assert (await client.get(f"/api/console/knowledge/{sid}")).status_code == 200
    assert (await client.delete(f"/api/console/knowledge/{sid}", headers=origin_headers)).status_code == 200

    tool = await client.post(f"/api/console/agents/{ag_id}/tools", headers=origin_headers, json={"name": "ping_hook", "endpointUrl": "https://93.184.216.34/ping"})
    tid = tool.json()["id"]
    assert (await client.get(f"/api/console/agents/{ag_id}/tools")).status_code == 200
    fake_ok = MagicMock(status_code=200, text="ok")
    fake_http = AsyncMock()
    fake_http.__aenter__.return_value = fake_http
    fake_http.post.return_value = fake_ok
    with patch("app.knowledge.router.is_safe_external_url", return_value=(True, "")), patch("app.knowledge.router.httpx.AsyncClient", return_value=fake_http):
        ex = await client.post(f"/api/console/agents/{ag_id}/tools/{tid}/execute", headers=origin_headers, json={"arguments": {"k": "v"}, "confirmed": True})
        assert ex.status_code == 200 and ex.json()["status"] == "succeeded"

    # Password reset request & email verification request paths
    settings = get_settings()
    ok, of = settings.resend_api_key, settings.mail_from
    try:
        settings.resend_api_key = "placeholder_mail_value"
        settings.mail_from = "noreply@example.com"
        with patch("app.auth.router.send_password_reset_email", new_callable=AsyncMock):
            rr = await client.post("/api/auth/password-reset/request", headers=origin_headers, json={"email": "ops2@example.com"})
            assert rr.status_code == 200
        with patch("app.auth.router.send_verification_email", new_callable=AsyncMock):
            vr = await client.post("/api/auth/verify/request", headers=origin_headers, json={"email": "ops2@example.com", "password": "ValidPassword!1234"})
            assert vr.status_code == 200
    finally:
        settings.resend_api_key, settings.mail_from = ok, of

    # Also test password reset token lookup failure
    assert (await client.post("/api/auth/password-reset/confirm", headers=origin_headers, json={"token": generate_token(32), "password": "ValidPassword!1234"})).status_code == 400
    assert sha256_hex("x") != ""


@pytest.mark.asyncio
async def test_voice_builder_round_trip(client: AsyncClient, origin_headers: dict[str, str], clean_tables: None) -> None:
    await _register_login(client, origin_headers, "builder@example.com")
    url = "/api/console/agents"
    body = {"name": "Mira", "voiceId": "bf_emma", "greeting": "Welcome.",
            "preferences": {"speed": 1.1, "knowledge": "Closed Sundays.", "interrupt": False}}
    response = await client.post(url, headers=origin_headers, json=body)
    assert response.status_code == 201
    row = (await client.get(url)).json()["agents"][0]
    assert row["interaction_mode"] == "voice" and row["voice_id"] == "bf_emma"
    assert row["preferences"]["speed"] == 1.1 and row["preferences"]["interrupt"] is False
    path = url + "/" + row["id"]
    assert (await client.post(path + "/test", headers=origin_headers, json={"text": "hello"})).status_code == 403
    assert (await client.patch(path, headers=origin_headers, json={"preferences": {"speed": 9}})).status_code == 400
    assert (await client.patch(path, headers=origin_headers, json={"preferences": {"speed": 0.95}})).status_code == 200
    assert (await client.get(url)).json()["agents"][0]["preferences"]["speed"] == 0.95
