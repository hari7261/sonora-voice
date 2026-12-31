"""Real-time LiveKit voice session lifecycle, short-lived JWT minting, and incremental metering."""

from __future__ import annotations

import datetime as dt
import json
import uuid
from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import (
    WorkspaceContext,
    require_internal_service,
    require_safe_origin,
    require_workspace,
    workspace_roles,
)
from app.conversations.runtime import get_account_agent, get_public_agent, resolve_conversation
from app.core.config import get_settings
from app.core.exceptions import AppError, ForbiddenError, NotFoundError, ServiceUnavailableError
from app.core.metrics import ACTIVE_VOICE_SESSIONS
from app.core.security import valid_uuid
from app.credits.service import finish_usage, reserve_credits
from app.database.session import SCHEMA, get_db

router = APIRouter(tags=["voice-sessions"])


def _mint_livekit_token(room_name: str, identity: str, metadata: dict[str, Any], ttl_seconds: int) -> str:
    """Generate a signed short-lived LiveKit room access token using the official SDK."""
    from livekit.api import AccessToken, VideoGrants

    settings = get_settings()
    token = (
        AccessToken(settings.livekit_api_key, settings.livekit_api_secret)
        .with_identity(identity)
        .with_name(metadata.get("participant_name", "visitor"))
        .with_metadata(json.dumps(metadata))
        .with_ttl(dt.timedelta(seconds=ttl_seconds))
        .with_grants(
            VideoGrants(
                room_join=True,
                room=room_name,
                can_publish=True,
                can_subscribe=True,
                can_publish_data=True,
            )
        )
    )
    return token.to_jwt()


class CreateVoiceSessionBody(BaseModel):
    sessionToken: str | None = None
    participantName: str = "Visitor"


class MeterCallbackBody(BaseModel):
    duration_seconds: int = 0
    interruption_count: int = 0
    asr_latency_ms: int | None = None
    llm_ttft_ms: int | None = None
    tts_ttfb_ms: int | None = None
    first_response_ms: int | None = None
    worker_id: str | None = None
    asr_provider: str | None = None
    tts_provider: str | None = None
    llm_model: str | None = None


class EndSessionBody(BaseModel):
    end_reason: str = "completed"
    duration_seconds: int = 0
    failed: bool = False


@router.get("/api/console/voice-sessions")
async def list_console_voice_sessions(
    ws: WorkspaceContext = Depends(workspace_roles("owner", "admin", "developer", "viewer")),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    rows = (
        await db.execute(
            text(
                f"""
                SELECT id::text, agent_id::text, conversation_id::text, room_name, status,
                       transport, duration_seconds, interruption_count, first_response_ms,
                       credits_charged, end_reason, started_at::text, ended_at::text
                FROM {SCHEMA}.vachaspati_voice_sessions
                WHERE account_id = :aid
                ORDER BY started_at DESC LIMIT 50
                """
            ),
            {"aid": ws.account_id},
        )
    ).mappings().all()
    return JSONResponse({"sessions": [dict(r) for r in rows]}, headers={"Cache-Control": "no-store"})


@router.post("/api/v1/agents/{agent_id}/voice/session")
async def create_voice_session(
    agent_id: str,
    request: Request,
    body: CreateVoiceSessionBody = CreateVoiceSessionBody(),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    if not valid_uuid(agent_id):
        raise AppError("Invalid agent ID", 400)
    settings = get_settings()
    if not settings.calls_configured:
        raise ServiceUnavailableError("Real-time LiveKit voice transport is not configured")

    origin = request.headers.get("origin")
    agent: dict[str, Any] | None = None
    cors_headers: dict[str, str] = {"Cache-Control": "no-store"}

    if request.cookies.get(settings.session_cookie_name):
        require_safe_origin(request)
        ws = await require_workspace(request, db, roles=("owner", "admin", "developer"))
        agent = await get_account_agent(db, ws.account_id, agent_id)
    elif origin:
        from app.api.v1_router import _widget_cors, _widget_throttle

        agent = await get_public_agent(db, agent_id, origin)
        if agent:
            cors_headers = _widget_cors(origin)
            if not await _widget_throttle(request, db, agent_id):
                return JSONResponse({"error": "Try again in one minute"}, 429, headers=cors_headers)

    if not agent:
        raise ForbiddenError("Agent unavailable for real-time voice on this origin")
    if "voice" not in str(agent.get("interaction_mode") or ""):
        raise ForbiddenError("Voice is disabled for this agent")

    prefs = agent.get("call_preferences") or {}
    context = "\n".join(filter(None, [
        "Reply in Hindi." if agent.get("language_code") == "hi" else "Reply in English.",
        prefs.get("business"), agent.get("instructions"), prefs.get("knowledge"),
        "Speak naturally in short turns. Never claim an action succeeded without confirmation.",
    ]))
    conv_id, conv_token = await resolve_conversation(db, agent["id"], body.sessionToken)
    reservation = await reserve_credits(db, agent["account_id"], "agent", 1, ttl_minutes=15)

    session_id = str(uuid.uuid4())
    room_name = f"vch_{agent['id'][:8]}_{session_id[:12]}"
    participant_id = f"user_{uuid.uuid4().hex[:12]}"

    await db.execute(
        text(
            f"""
            INSERT INTO {SCHEMA}.vachaspati_voice_sessions
              (id, account_id, agent_id, conversation_id, room_name, participant_identity,
               status, transport, llm_model, reservation_request_id, origin, expires_at)
            VALUES
              (:id, :aid, :agid, :cid, :room, :pid, 'created', 'livekit', :model, :rid, :origin,
               now() + make_interval(secs => :max_secs))
            """
        ),
        {
            "id": session_id,
            "aid": agent["account_id"],
            "agid": agent["id"],
            "cid": conv_id,
            "room": room_name,
            "pid": participant_id,
            "model": agent.get("llm_model"),
            "rid": reservation.request_id,
            "origin": origin or "dashboard",
            "max_secs": settings.voice_session_max_seconds,
        },
    )
    await db.commit()
    ACTIVE_VOICE_SESSIONS.inc()

    jwt_token = _mint_livekit_token(
        room_name=room_name,
        identity=participant_id,
        metadata={
            "session_id": session_id,
            "agent_id": agent["id"],
            "account_id": agent["account_id"],
            "conversation_id": conv_id,
            "language": agent.get("language_code") or "en",
            "voice_id": agent.get("voice_id") or "default",
            "participant_name": body.participantName[:60],
        },
        ttl_seconds=settings.voice_token_ttl_seconds,
    )

    worker_dispatched = False
    if settings.voice_worker_url and (settings.internal_service_token or settings.sherpa_worker_secret):
        import httpx

        from app.providers.openrouter_utils import build_agent_system_prompt

        headers = {}
        if settings.internal_service_token:
            headers["X-Internal-Service-Token"] = settings.internal_service_token
        elif settings.sherpa_worker_secret:
            headers["X-Worker-Secret"] = settings.sherpa_worker_secret
        try:
            async with httpx.AsyncClient(timeout=4.0) as client:
                dispatch_resp = await client.post(
                    f"{settings.voice_worker_url}/sessions/join",
                    headers=headers,
                    json={
                        "session_id": session_id,
                        "agent_id": agent["id"],
                        "room_name": room_name,
                        "model": agent.get("llm_model") or settings.openrouter_default_model,
                        "language": agent.get("language_code") or "en",
                        "voice": agent.get("voice_id") or "default",
                        "greeting": agent.get("greeting") or "",
                        "speed": prefs.get("speed", 1.0),
                        "interrupt": prefs.get("interrupt", True),
                        "silence_ms": prefs.get("silenceMs", 550),
                        "system_prompt": build_agent_system_prompt(
                            name=agent.get("name") or "",
                            instructions=context,
                            greeting=agent.get("greeting") or "",
                            voice_mode=True,
                        ),
                        "max_duration_seconds": settings.voice_session_max_seconds,
                    },
                )
                worker_dispatched = dispatch_resp.status_code in (200, 202)
        except httpx.HTTPError:
            worker_dispatched = False

    if not worker_dispatched:
        await end_voice_session(session_id, EndSessionBody(failed=True, end_reason="dispatch_failed"), db)
        return JSONResponse({"error": "Voice engine unavailable. Try again later."}, 503, headers=cors_headers)

    return JSONResponse(
        {
            "sessionId": session_id,
            "roomName": room_name,
            "livekitUrl": settings.livekit_public_url or settings.livekit_url,
            "token": jwt_token,
            "conversationId": conv_id,
            "sessionToken": conv_token,
            "maxDurationSeconds": settings.voice_session_max_seconds,
            "workerDispatched": worker_dispatched,
        },
        status_code=201,
        headers=cors_headers,
    )


@router.post("/api/v1/voice/sessions/{session_id}/meter", dependencies=[Depends(require_internal_service)])
async def meter_voice_session(
    session_id: str,
    body: MeterCallbackBody,
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    if not valid_uuid(session_id):
        raise AppError("Invalid session ID", 400)
    res = await db.execute(
        text(
            f"""
            UPDATE {SCHEMA}.vachaspati_voice_sessions
            SET status = 'active',
                connected_at = COALESCE(connected_at, now()),
                duration_seconds = GREATEST(duration_seconds, :dur),
                interruption_count = GREATEST(interruption_count, :intr),
                asr_latency_ms = COALESCE(:asr, asr_latency_ms),
                llm_ttft_ms = COALESCE(:llm, llm_ttft_ms),
                tts_ttfb_ms = COALESCE(:tts, tts_ttfb_ms),
                first_response_ms = COALESCE(:fr, first_response_ms),
                worker_id = COALESCE(:wid, worker_id),
                asr_provider = COALESCE(:asrp, asr_provider),
                tts_provider = COALESCE(:ttsp, tts_provider),
                llm_model = COALESCE(:lmodel, llm_model)
            WHERE id = :sid AND status IN ('created', 'active')
            RETURNING id
            """
        ),
        {
            "sid": session_id,
            "dur": max(0, body.duration_seconds),
            "intr": max(0, body.interruption_count),
            "asr": body.asr_latency_ms,
            "llm": body.llm_ttft_ms,
            "tts": body.tts_ttfb_ms,
            "fr": body.first_response_ms,
            "wid": body.worker_id,
            "asrp": body.asr_provider,
            "ttsp": body.tts_provider,
            "lmodel": body.llm_model,
        },
    )
    if res.first() is None:
        raise NotFoundError("Voice session not found")
    await db.commit()
    return JSONResponse({"ok": True})


@router.post("/api/v1/voice/sessions/{session_id}/end", dependencies=[Depends(require_internal_service)])
async def end_voice_session(
    session_id: str,
    body: EndSessionBody,
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    if not valid_uuid(session_id):
        raise AppError("Invalid session ID", 400)
    row = (
        await db.execute(
            text(
                f"""
                SELECT id::text, account_id::text, conversation_id::text,
                       reservation_request_id, status, duration_seconds
                FROM {SCHEMA}.vachaspati_voice_sessions
                WHERE id = :sid FOR UPDATE
                """
            ),
            {"sid": session_id},
        )
    ).mappings().first()
    if not row:
        raise NotFoundError("Voice session not found")
    if row["status"] in ("ended", "failed", "timeout", "expired"):
        return JSONResponse({"ok": True, "already_closed": True})

    final_duration = max(int(row["duration_seconds"]), max(0, body.duration_seconds))
    final_status = "failed" if body.failed else ("timeout" if body.end_reason == "timeout" else "ended")
    await db.execute(
        text(
            f"""
            UPDATE {SCHEMA}.vachaspati_voice_sessions
            SET status = :st, end_reason = :er, duration_seconds = :dur, ended_at = now()
            WHERE id = :sid
            """
        ),
        {"sid": session_id, "st": final_status, "er": body.end_reason[:120], "dur": final_duration},
    )
    if row["conversation_id"]:
        await db.execute(
            text(f"UPDATE {SCHEMA}.vachaspati_conversations SET ended_at = now() WHERE id = :cid AND ended_at IS NULL"),
            {"cid": row["conversation_id"]},
        )
    if row["reservation_request_id"]:
        await finish_usage(
            db,
            account_id=row["account_id"],
            request_id=row["reservation_request_id"],
            capability="agent",
            units=max(1, final_duration),
            charge=0 if body.failed else 1,
            status_code=503 if body.failed else 200,
            provider_model_id=None,
            failure_reason=body.end_reason if body.failed else None,
        )
    else:
        await db.commit()
    ACTIVE_VOICE_SESSIONS.dec()
    return JSONResponse({"ok": True, "status": final_status, "duration_seconds": final_duration})
