"""Developer API (/api/v1/*) and public embeddable widget endpoints (fixes SEC-06 CORS reflection)."""

from __future__ import annotations

import json
import math
from typing import Any

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import ApiKeyContext, api_key_scope
from app.auth.service import client_ip, get_platform_flag, is_rate_limited, record_attempt
from app.conversations.runtime import agent_chat, agent_chat_stream, get_public_agent
from app.core.config import get_settings
from app.core.exceptions import AppError, ForbiddenError, NotFoundError, ServiceUnavailableError
from app.core.security import LANG_RE, valid_uuid
from app.core.wav import inspect_wav
from app.credits.service import finish_usage, get_credit_balance, reserve_credits
from app.database.session import SCHEMA, get_db
from app.providers.inference import MAX_AUDIO_BYTES, synthesize_speech, transcribe_audio
from app.providers.openrouter_utils import is_openrouter_model_id

router = APIRouter(prefix="/api/v1", tags=["developer-and-widget-v1"])


def _widget_cors(origin: str) -> dict[str, str]:
    return {
        "Access-Control-Allow-Origin": origin,
        "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
        "Access-Control-Allow-Headers": "Content-Type, Authorization",
        "Vary": "Origin",
        "Cache-Control": "no-store",
    }


async def _widget_access(request: Request, db: AsyncSession, agent_id: str) -> tuple[dict[str, Any], dict[str, str]]:
    if not valid_uuid(agent_id):
        raise ForbiddenError("Agent not available")
    origin = request.headers.get("origin")
    if not origin and request.method == "GET":
        origin = f"{request.url.scheme}://{request.url.netloc}"
    if not origin:
        raise ForbiddenError("Agent not available")
    agent = await get_public_agent(db, agent_id, origin)
    if not agent:
        raise ForbiddenError("Agent is unavailable for this domain")
    return agent, _widget_cors(origin)


async def _widget_throttle(request: Request, db: AsyncSession, agent_id: str) -> bool:
    origin = request.headers.get("origin", "")
    key = f"widget:{agent_id}|{origin}|{client_ip(request)}"
    if await is_rate_limited(db, key, limit=15, window_minutes=1):
        return False
    await record_attempt(db, key)
    await db.commit()
    return True


class V1CreateAgentBody(BaseModel):
    name: str = ""
    instructions: str = ""
    llm_model: str = ""
    language: str = "en"


class V1SpeakBody(BaseModel):
    text: str = ""
    voice: str = ""
    language: str = "en"


class WidgetChatBody(BaseModel):
    text: str = ""
    sessionToken: str | None = None


class WidgetSpeakBody(BaseModel):
    text: str = ""


# --- Developer Bearer API-key endpoints ---

@router.get("/agents")
async def v1_list_agents(
    who: ApiKeyContext = Depends(api_key_scope("agents:read")),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    rows = (
        await db.execute(
            text(
                f"""
                SELECT id::text, name, status, language_code, llm_model, created_at::text
                FROM {SCHEMA}.vachaspati_agents
                WHERE account_id = :aid
                ORDER BY created_at DESC LIMIT 100
                """
            ),
            {"aid": who.account_id},
        )
    ).mappings().all()
    return JSONResponse({"data": [dict(r) for r in rows]}, headers={"Cache-Control": "no-store"})


@router.post("/agents")
async def v1_create_agent(
    body: V1CreateAgentBody,
    who: ApiKeyContext = Depends(api_key_scope("agents:write")),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    name = body.name.strip()
    instructions = body.instructions.strip()
    model = body.llm_model.strip()
    lang = body.language.strip() or "en"
    if not name or len(name) > 90 or len(instructions) > 10000 or not is_openrouter_model_id(model) or not LANG_RE.match(lang):
        raise AppError("Invalid agent settings", 400)
    agent_id = (
        await db.execute(
            text(
                f"""
                INSERT INTO {SCHEMA}.vachaspati_agents (account_id, name, instructions, llm_model, language_code, interaction_mode, status)
                VALUES (:aid, :name, :inst, :model, :lang, 'voice', 'draft')
                RETURNING id::text
                """
            ),
            {"aid": who.account_id, "name": name, "inst": instructions, "model": model, "lang": lang},
        )
    ).scalar_one()
    await db.commit()
    return JSONResponse({"id": agent_id, "status": "draft"}, status_code=201)


@router.get("/agents/{agent_id}")
async def v1_get_agent(
    agent_id: str,
    who: ApiKeyContext = Depends(api_key_scope("agents:read")),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    if not valid_uuid(agent_id):
        raise AppError("Invalid agent ID", 400)
    row = (
        await db.execute(
            text(
                f"""
                SELECT id::text, name, instructions, language_code, llm_model, status,
                       greeting, accent_color, interaction_mode
                FROM {SCHEMA}.vachaspati_agents
                WHERE id = :id AND account_id = :aid
                """
            ),
            {"id": agent_id, "aid": who.account_id},
        )
    ).mappings().first()
    if not row:
        raise NotFoundError("Agent not found")
    return JSONResponse({"agent": dict(row)})


@router.patch("/agents/{agent_id}")
async def v1_update_agent(
    agent_id: str,
    request: Request,
    who: ApiKeyContext = Depends(api_key_scope("agents:write")),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    if not valid_uuid(agent_id):
        raise AppError("Invalid agent ID", 400)
    b = await request.json()
    if not isinstance(b, dict):
        raise AppError("Invalid input", 400)
    name = b["name"].strip() if isinstance(b.get("name"), str) else None
    instructions = b["instructions"].strip() if isinstance(b.get("instructions"), str) else None
    model = b["llm_model"].strip() if isinstance(b.get("llm_model"), str) else None
    greeting = b["greeting"].strip() if isinstance(b.get("greeting"), str) else None
    status = b["status"] if isinstance(b.get("status"), str) else None
    if (
        (name is not None and (not name or len(name) > 90))
        or (instructions is not None and len(instructions) > 10000)
        or (model is not None and not is_openrouter_model_id(model))
        or (greeting is not None and len(greeting) > 300)
        or (status is not None and status not in ("draft", "active", "paused"))
    ):
        raise AppError("Invalid agent settings", 400)

    if status == "active":
        if not await get_platform_flag(db, "agent_publishing_enabled", True):
            raise ForbiddenError("Agent publishing is disabled")
        settings = get_settings()
        if not settings.openrouter_api_key:
            raise ServiceUnavailableError("OpenRouter is not configured")
        existing = (
            await db.execute(
                text(
                    f"SELECT interaction_mode FROM {SCHEMA}.vachaspati_agents WHERE account_id = :aid AND id = :id"
                ),
                {"aid": who.account_id, "id": agent_id},
            )
        ).first()
        if not existing:
            raise NotFoundError("Agent not found")
        if "voice" in existing[0] and not settings.calls_configured:
            raise ServiceUnavailableError("Speech worker is not configured")
        dcount = int(
            (
                await db.execute(
                    text(f"SELECT count(*) FROM {SCHEMA}.vachaspati_agent_domains WHERE agent_id = :id"),
                    {"id": agent_id},
                )
            ).scalar_one()
        )
        if dcount == 0:
            raise AppError("Configure allowed domains in the dashboard before publishing", 400)

    row = (
        await db.execute(
            text(
                f"""
                UPDATE {SCHEMA}.vachaspati_agents
                SET name = COALESCE(:name, name),
                    instructions = COALESCE(:inst, instructions),
                    llm_model = COALESCE(:model, llm_model),
                    greeting = COALESCE(:greet, greeting),
                    status = COALESCE(:status, status),
                    updated_at = now()
                WHERE id = :id AND account_id = :aid
                RETURNING id::text, status
                """
            ),
            {
                "id": agent_id,
                "aid": who.account_id,
                "name": name,
                "inst": instructions,
                "model": model,
                "greet": greeting,
                "status": status,
            },
        )
    ).mappings().first()
    if not row:
        raise NotFoundError("Not found")
    await db.commit()
    return JSONResponse({"agent": dict(row)})


@router.delete("/agents/{agent_id}")
async def v1_delete_agent(
    agent_id: str,
    who: ApiKeyContext = Depends(api_key_scope("agents:write")),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    if not valid_uuid(agent_id):
        raise AppError("Invalid agent ID", 400)
    res = await db.execute(
        text(f"DELETE FROM {SCHEMA}.vachaspati_agents WHERE id = :id AND account_id = :aid RETURNING id"),
        {"id": agent_id, "aid": who.account_id},
    )
    if res.first() is None:
        raise NotFoundError("Not found")
    await db.commit()
    return JSONResponse({"deleted": True})


@router.get("/usage")
async def v1_usage(
    who: ApiKeyContext = Depends(api_key_scope("usage:read")),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    balance = await get_credit_balance(db, who.account_id)
    return JSONResponse({"balance": balance}, headers={"Cache-Control": "no-store"})


@router.post("/audio/transcriptions")
async def v1_transcribe(
    request: Request,
    who: ApiKeyContext = Depends(api_key_scope("audio:write")),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    if int(request.headers.get("content-length") or 0) > MAX_AUDIO_BYTES + 10000:
        raise AppError("Audio exceeds 10 MB", 413)
    form = await request.form()
    upload = form.get("file")
    language = form.get("language")
    if upload is None or not hasattr(upload, "read"):
        raise AppError("A PCM16 WAV file (max 10 MB) is required", 400)
    if language is not None and (not isinstance(language, str) or not LANG_RE.match(language)):
        raise AppError("Invalid language", 400)
    raw = await upload.read(MAX_AUDIO_BYTES + 1)
    if len(raw) < 44 or len(raw) > MAX_AUDIO_BYTES:
        raise AppError("A PCM16 WAV file (max 10 MB) is required", 400)
    try:
        wav = inspect_wav(raw)
    except ValueError:
        raise AppError("Only valid PCM16 WAV, 0.1–120 seconds, is supported", 400) from None

    units = math.ceil(wav.seconds)
    reservation = await reserve_credits(db, who.account_id, "stt", units)
    try:
        out = await transcribe_audio(raw, language if isinstance(language, str) else "")
        await finish_usage(
            db, who.account_id, reservation.request_id, "stt", units, reservation.credits, 200, key_id=who.key_id
        )
        return JSONResponse(
            {"text": out["text"], "duration_seconds": wav.seconds, "request_id": reservation.request_id},
            headers={"Cache-Control": "no-store"},
        )
    except Exception as exc:
        await finish_usage(
            db, who.account_id, reservation.request_id, "stt", units, reservation.credits, 503,
            key_id=who.key_id, failure_reason=str(exc)[:180],
        )
        raise


@router.post("/audio/speech")
async def v1_speech(
    body: V1SpeakBody,
    who: ApiKeyContext = Depends(api_key_scope("audio:write")),
    db: AsyncSession = Depends(get_db),
) -> Response:
    text_in = body.text.strip()
    if not text_in or len(text_in) > 5000 or len(body.voice) > 100 or not LANG_RE.match(body.language):
        raise AppError("Invalid synthesis parameters", 400)
    reservation = await reserve_credits(db, who.account_id, "tts", len(text_in))
    try:
        audio = await synthesize_speech(text_in, body.voice.strip(), body.language)
        await finish_usage(
            db, who.account_id, reservation.request_id, "tts", len(text_in), reservation.credits, 200, key_id=who.key_id
        )
        return Response(
            content=audio,
            media_type="audio/wav",
            headers={"Cache-Control": "no-store", "X-Request-Id": reservation.request_id},
        )
    except Exception as exc:
        await finish_usage(
            db, who.account_id, reservation.request_id, "tts", len(text_in), reservation.credits, 503,
            key_id=who.key_id, failure_reason=str(exc)[:180],
        )
        raise


# --- Public Widget endpoints (approved Origin + throttle) ---

@router.options("/agents/{agent_id}/config")
@router.options("/agents/{agent_id}/chat")
@router.options("/agents/{agent_id}/chat/stream")
@router.options("/agents/{agent_id}/transcribe")
@router.options("/agents/{agent_id}/speak")
@router.options("/agents/{agent_id}/voice/session")
async def widget_options(agent_id: str, request: Request, db: AsyncSession = Depends(get_db)) -> Response:
    try:
        _, headers = await _widget_access(request, db, agent_id)
        return Response(status_code=204, headers=headers)
    except ForbiddenError:
        return Response(status_code=403)


@router.get("/agents/{agent_id}/config")
async def widget_config(agent_id: str, request: Request, db: AsyncSession = Depends(get_db)) -> JSONResponse:
    agent, headers = await _widget_access(request, db, agent_id)
    settings = get_settings()
    return JSONResponse(
        {
            "id": agent["id"],
            "name": agent["name"],
            "avatarEmoji": agent.get("avatar_emoji") or "🎙️",
            "greeting": agent.get("greeting") or "",
            "accentColor": agent.get("accent_color") or "#de6847",
            "interactionMode": agent.get("interaction_mode") or "voice-text",
            "language": agent.get("language_code") or "en",
            "voiceReady": settings.voice_ready,
            "realtimeReady": settings.calls_configured,
        },
        headers=headers,
    )


@router.post("/agents/{agent_id}/chat")
async def widget_chat(
    agent_id: str, body: WidgetChatBody, request: Request, db: AsyncSession = Depends(get_db)
) -> JSONResponse:
    # SEC-06 FIX: validate access FIRST; never reflect untrusted Origin on error.
    agent, headers = await _widget_access(request, db, agent_id)
    if agent.get("interaction_mode") == "voice":
        return JSONResponse({"error": "Start a voice call instead"}, 403, headers=headers)
    if not await _widget_throttle(request, db, agent_id):
        return JSONResponse({"error": "Too many requests"}, status_code=429, headers=headers)
    try:
        result = await agent_chat(db, agent, body.text, body.sessionToken)
        return JSONResponse(result, headers=headers)
    except AppError as exc:
        return JSONResponse({"error": exc.message}, status_code=exc.status_code, headers=headers)


@router.post("/agents/{agent_id}/chat/stream")
async def widget_chat_stream(
    agent_id: str, body: WidgetChatBody, request: Request, db: AsyncSession = Depends(get_db)
) -> Response:
    agent, headers = await _widget_access(request, db, agent_id)
    if agent.get("interaction_mode") == "voice":
        return JSONResponse({"error": "Start a voice call instead"}, 403, headers=headers)
    if not await _widget_throttle(request, db, agent_id):
        return JSONResponse({"error": "Too many requests"}, status_code=429, headers=headers)
    conv_id, active_token, gen = await agent_chat_stream(db, agent, body.text, body.sessionToken)

    async def _sse():
        yield f"data: {json.dumps({'type': 'meta', 'conversationId': conv_id, 'sessionToken': active_token})}\n\n"
        try:
            async for delta in gen:
                yield f"data: {json.dumps({'type': 'delta', 'text': delta})}\n\n"
            yield f"data: {json.dumps({'type': 'done'})}\n\n"
        except Exception:
            yield f"data: {json.dumps({'type': 'error', 'error': 'Stream interrupted'})}\n\n"

    return StreamingResponse(
        _sse(),
        media_type="text/event-stream",
        headers={**headers, "X-Accel-Buffering": "no"},
    )


@router.post("/agents/{agent_id}/transcribe")
async def widget_transcribe(
    agent_id: str, request: Request, db: AsyncSession = Depends(get_db)
) -> JSONResponse:
    agent, headers = await _widget_access(request, db, agent_id)
    if "voice" not in str(agent.get("interaction_mode") or ""):
        return JSONResponse({"error": "Voice disabled for this agent"}, status_code=403, headers=headers)
    if not await _widget_throttle(request, db, agent_id):
        return JSONResponse({"error": "Too many requests"}, status_code=429, headers=headers)
    if int(request.headers.get("content-length") or 0) > MAX_AUDIO_BYTES + 20000:
        return JSONResponse({"error": "Audio exceeds 10 MB"}, status_code=413, headers=headers)
    form = await request.form()
    upload = form.get("file")
    if upload is None or not hasattr(upload, "read"):
        return JSONResponse({"error": "PCM16 WAV audio is required"}, status_code=400, headers=headers)
    raw = await upload.read(MAX_AUDIO_BYTES + 1)
    if len(raw) < 44 or len(raw) > MAX_AUDIO_BYTES:
        return JSONResponse({"error": "PCM16 WAV audio is required"}, status_code=400, headers=headers)
    try:
        wav = inspect_wav(raw)
    except ValueError:
        return JSONResponse({"error": "Invalid WAV or duration"}, status_code=400, headers=headers)
    seconds = math.ceil(wav.seconds)
    reservation = await reserve_credits(db, agent["account_id"], "stt", seconds)
    try:
        output = await transcribe_audio(raw, agent.get("language_code") or "en")
        await finish_usage(db, agent["account_id"], reservation.request_id, "stt", seconds, reservation.credits, 200)
        return JSONResponse({"text": output["text"], "seconds": wav.seconds}, headers=headers)
    except Exception:
        await finish_usage(db, agent["account_id"], reservation.request_id, "stt", seconds, reservation.credits, 503)
        return JSONResponse({"error": "Speech recognition currently unavailable"}, status_code=503, headers=headers)


@router.post("/agents/{agent_id}/speak")
async def widget_speak(
    agent_id: str, body: WidgetSpeakBody, request: Request, db: AsyncSession = Depends(get_db)
) -> Response:
    agent, headers = await _widget_access(request, db, agent_id)
    if "voice" not in str(agent.get("interaction_mode") or ""):
        return JSONResponse({"error": "Voice disabled for this agent"}, status_code=403, headers=headers)
    if not await _widget_throttle(request, db, agent_id):
        return JSONResponse({"error": "Too many requests"}, status_code=429, headers=headers)
    speak_text = body.text.strip()
    if not speak_text or len(speak_text) > 5000:
        return JSONResponse({"error": "Invalid text"}, status_code=400, headers=headers)
    reservation = await reserve_credits(db, agent["account_id"], "tts", len(speak_text))
    try:
        audio = await synthesize_speech(speak_text, agent.get("voice_id") or "", agent.get("language_code") or "en")
        await finish_usage(db, agent["account_id"], reservation.request_id, "tts", len(speak_text), reservation.credits, 200)
        return Response(content=audio, media_type="audio/wav", headers=headers)
    except Exception:
        await finish_usage(db, agent["account_id"], reservation.request_id, "tts", len(speak_text), reservation.credits, 503)
        return JSONResponse({"error": "Voice synthesis currently unavailable"}, status_code=503, headers=headers)
