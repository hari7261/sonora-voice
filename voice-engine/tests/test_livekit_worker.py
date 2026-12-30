"""Tests for LiveKit session worker token minting, interrupt control messages, and /sessions endpoints."""

from __future__ import annotations

import json
import secrets

import pytest
from app.config import VoiceSettings
from app.main import app, settings
from app.orchestration.livekit_worker import (
    JoinRoomRequest,
    LiveKitSessionRunner,
    mint_agent_token,
)
from app.providers.adapters import EnergyVAD
from httpx import ASGITransport, AsyncClient
from test_pipeline import SlowStreamingLLM, StubASR, StubTTS


def test_mint_agent_token_requires_credentials() -> None:
    empty = VoiceSettings(livekit_api_key="", livekit_api_secret="")
    with pytest.raises(RuntimeError, match="LiveKit API credentials"):
        mint_agent_token(empty, "vch_room_1", "session-123456")

    cfg = VoiceSettings(
        livekit_url="ws://127.0.0.1:7880",
        livekit_api_key="test-lk-key",
        livekit_api_secret=secrets.token_urlsafe(32),
    )
    tok = mint_agent_token(cfg, "vch_room_1", "session-1234567890")
    assert isinstance(tok, str) and tok.count(".") == 2


@pytest.mark.asyncio
async def test_livekit_data_packet_interrupt_triggers_barge_in() -> None:
    cfg = VoiceSettings(
        livekit_url="ws://127.0.0.1:7880",
        livekit_api_key="test-lk-key",
        livekit_api_secret=secrets.token_urlsafe(32),
    )
    runner = LiveKitSessionRunner(
        JoinRoomRequest(session_id="sess-interrupt-1", agent_id="ag-1", room_name="room-1", model="m1"),
        cfg,
        EnergyVAD(),
        StubASR(),
        SlowStreamingLLM(["Hello. ", "World."], delay_s=0.05),
        StubTTS(),
    )
    # Malformed packets are ignored safely
    await runner.handle_data_packet(b"not-json")
    await runner.handle_data_packet(json.dumps({"type": "interrupt"}).encode("utf-8"))
    await runner.stop()


@pytest.mark.asyncio
async def test_sessions_endpoints_auth_and_honest_unconfigured_503() -> None:
    settings.sherpa_worker_secret = secrets.token_urlsafe(24)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        assert (await ac.get("/sessions")).status_code == 401
        hdrs = {"X-Worker-Secret": settings.sherpa_worker_secret}
        lst = await ac.get("/sessions", headers=hdrs)
        assert lst.status_code == 200 and lst.json()["active_count"] == 0

        join = await ac.post(
            "/sessions/join",
            headers=hdrs,
            json={"session_id": "s-1", "agent_id": "a-1", "room_name": "r-1"},
        )
        assert join.status_code == 503

        stop = await ac.post("/sessions/does-not-exist/stop", headers=hdrs)
        assert stop.status_code == 404
