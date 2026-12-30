"""Tests for OpenRouter adapter, speech inference client, agent runtime, health probes, email helpers, and Celery tasks."""

from __future__ import annotations

import json
import struct
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from sqlalchemy import text

from app.auth.service import send_password_reset_email, send_verification_email
from app.conversations.runtime import agent_chat, agent_chat_stream, retrieve_agent_knowledge
from app.core.config import get_settings
from app.core.exceptions import AppError, AuthError, ServiceUnavailableError
from app.database.session import SCHEMA, db_session
from app.providers import openrouter as or_mod
from app.providers.inference import clean_speech_text, synthesize_speech, transcribe_audio
from app.providers.router import actual_service_health, record_service_health


def _make_wav(duration_s: float = 0.5, sample_rate: int = 16000) -> bytes:
    n = int(duration_s * sample_rate)
    data = b"\x00\x00" * n
    header = struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF", 36 + len(data), b"WAVE", b"fmt ", 16, 1, 1, sample_rate,
        sample_rate * 2, 2, 16, b"data", len(data),
    )
    return header + data


class _FakeStreamResp:
    def __init__(self, status_code: int, lines: list[str]) -> None:
        self.status_code = status_code
        self._lines = lines

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def aiter_lines(self):
        for line in self._lines:
            yield line


def _mock_http_response(status_code: int, json_data: dict | None = None, content: bytes = b"") -> MagicMock:
    resp = MagicMock()
    resp.status_code = status_code
    resp.json.return_value = json_data or {}
    resp.content = content
    resp.text = json.dumps(json_data or {})
    return resp


def test_clean_speech_text_strips_markdown() -> None:
    raw = "## Heading\n**Hello** *world* `code` [link](https://example.com) — done!\n- item"
    cleaned = clean_speech_text(raw)
    assert "**" not in cleaned
    assert "##" not in cleaned
    assert "Hello world" in cleaned
    assert "link" in cleaned


@pytest.mark.asyncio
async def test_speech_inference_client_success_and_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    wav = _make_wav(0.3)
    fake_client = AsyncMock()
    fake_client.__aenter__.return_value = fake_client

    # Transcribe success
    fake_client.post.return_value = _mock_http_response(200, {"text": "Namaste", "duration_seconds": 0.3})
    with patch("app.providers.inference.httpx.AsyncClient", return_value=fake_client):
        out = await transcribe_audio(wav, "hi")
        assert out["text"] == "Namaste"

    # Transcribe 422 / 400 / 500 / empty
    fake_client.post.return_value = _mock_http_response(422)
    with patch("app.providers.inference.httpx.AsyncClient", return_value=fake_client), pytest.raises(AppError):
        await transcribe_audio(wav, "en")

    fake_client.post.return_value = _mock_http_response(400)
    with patch("app.providers.inference.httpx.AsyncClient", return_value=fake_client), pytest.raises(AppError):
        await transcribe_audio(wav, "en")

    fake_client.post.return_value = _mock_http_response(502)
    with patch("app.providers.inference.httpx.AsyncClient", return_value=fake_client), pytest.raises(ServiceUnavailableError):
        await transcribe_audio(wav, "en")

    fake_client.post.return_value = _mock_http_response(200, {"text": "   "})
    with patch("app.providers.inference.httpx.AsyncClient", return_value=fake_client), pytest.raises(ServiceUnavailableError):
        await transcribe_audio(wav, "en")

    with pytest.raises(AppError):
        await transcribe_audio(b"tiny", "en")

    # Synthesize success & error
    fake_client.post.return_value = _mock_http_response(200, content=wav)
    with patch("app.providers.inference.httpx.AsyncClient", return_value=fake_client):
        audio = await synthesize_speech("Hello **world**", "default", "en")
        assert audio == wav

    fake_client.post.return_value = _mock_http_response(503)
    with patch("app.providers.inference.httpx.AsyncClient", return_value=fake_client), pytest.raises(ServiceUnavailableError):
        await synthesize_speech("Hello", "default", "en")

    fake_client.post.return_value = _mock_http_response(200, content=b"short")
    with patch("app.providers.inference.httpx.AsyncClient", return_value=fake_client), pytest.raises(ServiceUnavailableError):
        await synthesize_speech("Hello", "default", "en")


@pytest.mark.asyncio
async def test_openrouter_catalog_sync_generate_and_stream(clean_tables: None) -> None:
    or_mod._catalog_failures = 0
    or_mod._catalog_open_until = 0.0

    catalog_payload = {
        "data": [
            {
                "id": "nvidia/nemotron-3.5-lightning:free",
                "name": "Nemotron Free",
                "context_length": 131072,
                "architecture": {"input_modalities": ["text"], "output_modalities": ["text"]},
                "pricing": {"prompt": "0", "completion": "0", "request": "0"},
            },
            {
                "id": "openrouter/free",
                "name": "Free Router",
                "context_length": 131072,
                "architecture": {"input_modalities": ["text"], "output_modalities": ["text"]},
                "pricing": {"prompt": "0", "completion": "0", "request": "0"},
            },
        ]
    }
    fake_client = AsyncMock()
    fake_client.__aenter__.return_value = fake_client
    fake_client.get.return_value = _mock_http_response(200, catalog_payload)
    fake_client.post.return_value = _mock_http_response(
        200,
        {
            "model": "nvidia/nemotron-3.5-lightning:free",
            "choices": [{"message": {"content": "<think>internal</think>Hi there!"}}],
            "usage": {"prompt_tokens": 12, "completion_tokens": 4},
        },
    )

    with patch("app.providers.openrouter.httpx.AsyncClient", return_value=fake_client):
        async with db_session() as db:
            synced = await or_mod.sync_free_fallback_registry(db)
            assert synced["models"] == 2
            reply = await or_mod.generate_reply(
                db, "nvidia/nemotron-3.5-lightning:free", [{"role": "user", "content": "Hi"}]
            )
            assert reply.text == "Hi there!"
            assert reply.prompt_tokens == 12

            # Stream success
            sse_lines = [
                'data: {"choices":[{"delta":{"content":"Hello "}}]}',
                "data: invalid-json",
                'data: {"choices":[{"delta":{"content":"world!"}}]}',
                "data: [DONE]",
            ]
            fake_client.stream = MagicMock(return_value=_FakeStreamResp(200, sse_lines))
            chunks = [
                c
                async for c in or_mod.stream_reply(
                    db, "nvidia/nemotron-3.5-lightning:free", [{"role": "user", "content": "Hi"}]
                )
            ]
            assert "".join(chunks) == "Hello world!"

            # Stream error
            fake_client.stream = MagicMock(return_value=_FakeStreamResp(502, []))
            with pytest.raises(ServiceUnavailableError):
                async for _ in or_mod.stream_reply(
                    db, "nvidia/nemotron-3.5-lightning:free", [{"role": "user", "content": "Hi"}]
                ):
                    pass

            # Empty response error
            fake_client.post.return_value = _mock_http_response(200, {"choices": [{"message": {"content": ""}}]})
            with pytest.raises(ServiceUnavailableError):
                await or_mod.generate_reply(
                    db, "nvidia/nemotron-3.5-lightning:free", [{"role": "user", "content": "Hi"}]
                )

    # Test catalog circuit breaker after 3 failures
    or_mod._catalog_failures = 0
    or_mod._catalog_open_until = 0.0
    fake_client.get.return_value = _mock_http_response(500)
    with patch("app.providers.openrouter.httpx.AsyncClient", return_value=fake_client):
        for _ in range(3):
            with pytest.raises(ServiceUnavailableError):
                await or_mod.fetch_live_free_models(force_fresh=True)
        await or_mod.cache_delete(or_mod._CATALOG_CACHE_KEY)
        with pytest.raises(ServiceUnavailableError, match="circuit"):
            await or_mod.fetch_live_free_models(force_fresh=False)
    or_mod._catalog_failures = 0
    or_mod._catalog_open_until = 0.0


@pytest.mark.asyncio
async def test_agent_runtime_chat_stream_and_rag(client, origin_headers, clean_tables: None) -> None:
    await client.post(
        "/api/auth/register",
        headers=origin_headers,
        json={"email": "rt@example.com", "password": "ValidPassword!1234", "displayName": "RT"},
    )
    ag_id = (
        await client.post(
            "/api/console/agents",
            headers=origin_headers,
            json={"name": "RT Bot", "instructions": "Helpful", "interactionMode": "voice-text"},
        )
    ).json()["id"]
    await client.post(
        "/api/console/knowledge",
        headers=origin_headers,
        json={"name": "Hours", "sourceType": "text", "content": "Support hours are nine to five daily.", "agentIds": [ag_id]},
    )

    async with db_session() as db:
        row = (
            await db.execute(
                text(f"SELECT id::text, account_id::text, name, instructions, greeting, llm_model, interaction_mode FROM {SCHEMA}.vachaspati_agents WHERE id = :i"),
                {"i": ag_id},
            )
        ).mappings().one()
        agent = dict(row)

        rag = await retrieve_agent_knowledge(db, agent["account_id"], ag_id, "support hours")
        assert len(rag) == 1

        # Invalid session token rejected
        with pytest.raises(AuthError):
            await agent_chat(db, agent, "Hi", session_token="bad")

        fake_reply = or_mod.AiResponse(text="Open 9 to 5.", model_used="nvidia/nemotron-3.5-lightning:free", free_fallbacks_offered=1)
        with patch("app.conversations.runtime.generate_reply", new_callable=AsyncMock, return_value=fake_reply):
            res = await agent_chat(db, agent, "What are your support hours?")
            assert res["text"] == "Open 9 to 5."
            # Follow-up turn uses persisted history
            res2 = await agent_chat(db, agent, "Thanks!", session_token=res["sessionToken"])
            assert res2["conversationId"] == res["conversationId"]

        async def _fake_stream(*_args, **_kwargs):
            yield "Hello "
            yield "stream!"

        with patch("app.conversations.runtime.stream_reply", side_effect=_fake_stream):
            _cid, _tok, gen = await agent_chat_stream(db, agent, "Stream test", session_token=res["sessionToken"])
            out = [c async for c in gen]
            assert "".join(out) == "Hello stream!"

        # Maintenance mode blocks execution
        await db.execute(
            text(f"UPDATE {SCHEMA}.vachaspati_platform_settings SET value = 'true'::jsonb WHERE key = 'maintenance_mode'")
        )
        await db.commit()
        with pytest.raises(ServiceUnavailableError, match="PLATFORM_MAINTENANCE"):
            await agent_chat(db, agent, "During maintenance")


@pytest.mark.asyncio
async def test_service_health_probes_and_email_helpers(clean_tables: None) -> None:
    fake_client = AsyncMock()
    fake_client.__aenter__.return_value = fake_client
    fake_client.get.return_value = _mock_http_response(200)
    fake_client.post.return_value = _mock_http_response(200, {"id": "email_123"})

    with patch("app.providers.router.httpx.AsyncClient", return_value=fake_client):
        checks = await actual_service_health()
        assert any(c["service"] == "postgres" and c["status"] == "healthy" for c in checks)
        async with db_session() as db:
            recorded = await record_service_health(db)
            assert len(recorded) == len(checks)

    # Probe error path
    fake_client.get.side_effect = httpx.ConnectError("down")
    with patch("app.providers.router.httpx.AsyncClient", return_value=fake_client):
        checks_down = await actual_service_health()
        assert any(c["status"] == "unavailable" for c in checks_down)

    # Email helpers (configured vs unconfigured)
    settings = get_settings()
    orig_key, orig_from = settings.resend_api_key, settings.mail_from
    try:
        settings.resend_api_key = ""
        settings.mail_from = ""
        with pytest.raises(ServiceUnavailableError):
            await send_password_reset_email("a@example.com", "tok")

        settings.resend_api_key = "placeholder_mail_value"
        settings.mail_from = "noreply@example.com"
        with patch("app.auth.service.httpx.AsyncClient", return_value=fake_client):
            await send_password_reset_email("a@example.com", "tok123")
            async with db_session() as db:
                await db.execute(
                    text(f"INSERT INTO {SCHEMA}.vachaspati_users (email, password_hash, display_name) VALUES ('em@example.com', 'h', 'E')")
                )
                uid = (await db.execute(text(f"SELECT id::text FROM {SCHEMA}.vachaspati_users WHERE email='em@example.com'"))).scalar_one()
                await send_verification_email(db, "em@example.com", uid)
                await db.commit()
    finally:
        settings.resend_api_key = orig_key
        settings.mail_from = orig_from


def test_celery_tasks_registered() -> None:
    from app.tasks import celery_app as mod

    names = {k for k in mod.celery_app.tasks if k.startswith("vachaspati.")}
    assert {
        "vachaspati.reconcile_reservations",
        "vachaspati.cleanup_rate_limits",
        "vachaspati.sync_openrouter_catalog",
    }.issubset(names)
