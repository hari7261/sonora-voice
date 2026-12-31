"""Console agent management CRUD and test sandbox (fixes BUG-02 double-division billing and SEC-05 viewer spending)."""

from __future__ import annotations

import math
from typing import Any

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import WorkspaceContext, require_safe_origin, workspace_roles
from app.auth.service import get_platform_flag
from app.conversations.runtime import agent_chat, default_agent_model, get_account_agent
from app.core.config import get_settings
from app.core.exceptions import AppError, ForbiddenError, NotFoundError, ServiceUnavailableError
from app.core.security import HEX_COLOR_RE, LANG_RE, normalize_domain, valid_emoji_logo, valid_uuid
from app.core.wav import inspect_wav
from app.credits.service import finish_usage, reserve_credits
from app.database.session import SCHEMA, get_db
from app.providers.inference import MAX_AUDIO_BYTES, synthesize_speech, transcribe_audio
from app.providers.openrouter_utils import is_openrouter_model_id

router = APIRouter(prefix="/api/console/agents", tags=["console-agents"])


class CallPreferences(BaseModel):
    business: str = Field(default="", max_length=100)
    purpose: str = Field(default="Custom", max_length=80)
    speed: float = Field(default=1, ge=0.8, le=1.2)
    silenceMs: int = Field(default=550, ge=350, le=1500)
    interrupt: bool = True
    knowledge: str = Field(default="", max_length=6000)


class CreateAgentBody(BaseModel):
    name: str = ""
    instructions: str = ""
    language: str = "en"
    avatarEmoji: str | None = None
    interactionMode: str = "voice"
    voiceId: str = Field(default="af_heart", max_length=100)
    preferences: CallPreferences = Field(default_factory=CallPreferences)
    llmModel: str | None = None
    greeting: str = ""


@router.get("")
async def list_agents(
    ws: WorkspaceContext = Depends(workspace_roles("owner", "admin", "developer", "viewer")),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    rows = (
        await db.execute(
            text(
                f"""
                SELECT a.id::text, a.name, a.avatar_emoji, a.instructions, a.status,
                       a.language_code, a.voice_id, a.call_preferences AS preferences, a.llm_model, a.greeting,
                       a.accent_color, a.interaction_mode, a.created_at::text,
                       COALESCE(array_agg(d.domain) FILTER (WHERE d.domain IS NOT NULL), '{{}}'::text[]) AS domains
                FROM {SCHEMA}.vachaspati_agents a
                LEFT JOIN {SCHEMA}.vachaspati_agent_domains d ON d.agent_id = a.id
                WHERE a.account_id = :aid
                GROUP BY a.id
                ORDER BY a.created_at DESC
                """
            ),
            {"aid": ws.account_id},
        )
    ).mappings().all()
    return JSONResponse(
        {"agents": [dict(r) for r in rows], "account_id": ws.account_id},
        headers={"Cache-Control": "no-store"},
    )


@router.post("", dependencies=[Depends(require_safe_origin)])
async def create_agent(
    body: CreateAgentBody,
    ws: WorkspaceContext = Depends(workspace_roles("owner", "admin", "developer")),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    name = body.name.strip()
    instructions = body.instructions.strip()
    language = body.language.strip() or "en"
    emoji = valid_emoji_logo(body.avatarEmoji) if body.avatarEmoji is not None else "🎙️"
    mode = body.interactionMode
    requested_model = body.llmModel.strip() if body.llmModel and is_openrouter_model_id(body.llmModel.strip()) else ""
    llm_model = requested_model or default_agent_model()

    if (
        not name
        or len(name) > 90
        or len(instructions) > 10000
        or emoji is None
        or mode not in ("voice-text", "voice", "text")
        or not LANG_RE.match(language)
    ):
        raise AppError("Specify a valid agent name, emoji, language and description", 400)

    greeting = body.greeting.strip()[:300]
    agent_id = (
        await db.execute(
            text(
                f"""
                INSERT INTO {SCHEMA}.vachaspati_agents
                  (account_id, name, avatar_emoji, instructions, language_code, llm_model, greeting, interaction_mode, voice_id, call_preferences, status)
                VALUES (:aid, :name, :emoji, :inst, :lang, :model, :greet, :mode, :vid, CAST(:prefs AS jsonb), 'draft')
                RETURNING id::text
                """
            ),
            {
                "aid": ws.account_id,
                "name": name,
                "emoji": emoji,
                "inst": instructions,
                "lang": language,
                "model": llm_model,
                "greet": greeting,
                "mode": mode,
                "vid": body.voiceId,
                "prefs": body.preferences.model_dump_json(),
            },
        )
    ).scalar_one()
    await db.commit()
    return JSONResponse({"id": agent_id, "status": "draft"}, status_code=201)


@router.patch("/{agent_id}", dependencies=[Depends(require_safe_origin)])
async def update_agent(
    agent_id: str,
    request: Request,
    ws: WorkspaceContext = Depends(workspace_roles("owner", "admin", "developer")),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    if not valid_uuid(agent_id):
        raise AppError("Invalid agent ID", 400)
    data: dict[str, Any] = await request.json()
    if not isinstance(data, dict):
        raise AppError("Invalid request", 400)

    prefs = None
    if "preferences" in data:
        try:
            prefs = CallPreferences.model_validate(data["preferences"]).model_dump_json()
        except ValueError:
            raise AppError("Invalid call settings", 400) from None
    name = data["name"].strip() if isinstance(data.get("name"), str) else None
    emoji = valid_emoji_logo(data["avatarEmoji"]) if "avatarEmoji" in data else None
    instructions = data["instructions"].strip() if isinstance(data.get("instructions"), str) else None
    greeting = data["greeting"].strip() if isinstance(data.get("greeting"), str) else None
    llm_model = (
        data["llmModel"].strip()
        if isinstance(data.get("llmModel"), str) and data["llmModel"].strip()
        else None
    )
    voice_id = data["voiceId"].strip() if isinstance(data.get("voiceId"), str) else None
    language = data["language"].strip() if isinstance(data.get("language"), str) else None
    accent_color = data["accentColor"].strip() if isinstance(data.get("accentColor"), str) else None
    mode = data["interactionMode"] if isinstance(data.get("interactionMode"), str) else None
    status = data["status"] if isinstance(data.get("status"), str) else None
    domains = data["domains"] if isinstance(data.get("domains"), list) else None

    if (
        (name is not None and (not name or len(name) > 90))
        or ("avatarEmoji" in data and emoji is None)
        or (instructions is not None and len(instructions) > 10000)
        or (greeting is not None and len(greeting) > 300)
        or (llm_model is not None and not is_openrouter_model_id(llm_model))
        or (language is not None and not LANG_RE.match(language))
        or (accent_color is not None and not HEX_COLOR_RE.match(accent_color))
        or (mode is not None and mode not in ("voice-text", "voice", "text"))
        or (status is not None and status not in ("draft", "active", "paused"))
        or (voice_id is not None and len(voice_id) > 100)
        or (domains is not None and (len(domains) > 20 or any(not isinstance(d, str) or normalize_domain(d) is None for d in domains)))
    ):
        raise AppError("Invalid agent configuration", 400)

    existing = (
        await db.execute(
            text(
                f"""
                SELECT id::text, llm_model, interaction_mode
                FROM {SCHEMA}.vachaspati_agents
                WHERE id = :id AND account_id = :aid
                FOR UPDATE
                """
            ),
            {"id": agent_id, "aid": ws.account_id},
        )
    ).mappings().first()
    if not existing:
        raise NotFoundError("Agent not found")

    if domains is not None:
        await db.execute(
            text(f"DELETE FROM {SCHEMA}.vachaspati_agent_domains WHERE agent_id = :id"),
            {"id": agent_id},
        )
        cleaned_domains = sorted({normalize_domain(d) for d in domains if normalize_domain(d)})
        for d in cleaned_domains:
            await db.execute(
                text(f"INSERT INTO {SCHEMA}.vachaspati_agent_domains (agent_id, domain) VALUES (:id, :d)"),
                {"id": agent_id, "d": d},
            )

    resolved_model = (
        llm_model
        or (existing["llm_model"] if is_openrouter_model_id(existing["llm_model"]) else default_agent_model())
    )
    if status == "active":
        if not await get_platform_flag(db, "agent_publishing_enabled", True):
            await db.rollback()
            raise ForbiddenError("Agent publishing is disabled by platform administration")
        settings = get_settings()
        if not settings.openrouter_api_key:
            await db.rollback()
            raise ServiceUnavailableError("OpenRouter is not configured on the server")
        active_mode = mode or existing["interaction_mode"]
        if "voice" in active_mode and not settings.calls_configured:
            await db.rollback()
            raise ServiceUnavailableError(
                "Connect LiveKit and the voice engine before publishing."
            )
        domain_count = int(
            (
                await db.execute(
                    text(f"SELECT count(*) FROM {SCHEMA}.vachaspati_agent_domains WHERE agent_id = :id"),
                    {"id": agent_id},
                )
            ).scalar_one()
        )
        if domain_count == 0:
            await db.rollback()
            raise AppError("Add at least one allowed domain before deploying", 400)

    await db.execute(
        text(
            f"""
            UPDATE {SCHEMA}.vachaspati_agents
            SET name = COALESCE(:name, name),
                avatar_emoji = COALESCE(:emoji, avatar_emoji),
                instructions = COALESCE(:inst, instructions),
                greeting = COALESCE(:greet, greeting),
                llm_model = :model,
                call_preferences = COALESCE(CAST(:prefs AS jsonb), call_preferences),
                voice_id = COALESCE(:voice, voice_id),
                language_code = COALESCE(:lang, language_code),
                accent_color = COALESCE(:color, accent_color),
                interaction_mode = COALESCE(:mode, interaction_mode),
                status = COALESCE(:status, status),
                updated_at = now()
            WHERE id = :id AND account_id = :aid
            """
        ),
        {
            "id": agent_id,
            "aid": ws.account_id,
            "name": name,
            "emoji": emoji,
            "inst": instructions,
            "greet": greeting,
            "model": resolved_model,
            "voice": voice_id,
            "prefs": prefs,
            "lang": language,
            "color": accent_color,
            "mode": mode,
            "status": status,
        },
    )
    await db.commit()
    return JSONResponse({"ok": True})


@router.delete("/{agent_id}", dependencies=[Depends(require_safe_origin)])
async def delete_agent(
    agent_id: str,
    ws: WorkspaceContext = Depends(workspace_roles("owner", "admin")),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    if not valid_uuid(agent_id):
        raise AppError("Invalid agent ID", 400)
    res = await db.execute(
        text(f"DELETE FROM {SCHEMA}.vachaspati_agents WHERE id = :id AND account_id = :aid RETURNING id"),
        {"id": agent_id, "aid": ws.account_id},
    )
    if res.first() is None:
        raise NotFoundError("Not found")
    await db.commit()
    return JSONResponse({"ok": True})


@router.get("/{agent_id}/test")
async def get_agent_test_status(
    agent_id: str,
    ws: WorkspaceContext = Depends(workspace_roles("owner", "admin", "developer", "viewer")),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    if not valid_uuid(agent_id):
        raise AppError("Invalid agent ID", 400)
    agent = await get_account_agent(db, ws.account_id, agent_id)
    if not agent:
        raise NotFoundError("Agent not found")
    settings = get_settings()
    return JSONResponse(
        {
            "openrouterReady": bool(settings.openrouter_api_key),
            "voiceReady": settings.voice_ready,
            "realtimeReady": settings.calls_configured,
        },
        headers={"Cache-Control": "no-store"},
    )


@router.post("/{agent_id}/test", dependencies=[Depends(require_safe_origin)])
async def run_agent_test(
    agent_id: str,
    request: Request,
    # SEC-05 FIX: viewers cannot spend workspace credits in test sandbox.
    ws: WorkspaceContext = Depends(workspace_roles("owner", "admin", "developer")),
    db: AsyncSession = Depends(get_db),
) -> Response:
    if not valid_uuid(agent_id):
        raise AppError("Invalid agent ID", 400)
    agent = await get_account_agent(db, ws.account_id, agent_id)
    if not agent:
        raise NotFoundError("Agent not found")

    content_type = request.headers.get("content-type", "")
    if "multipart/form-data" in content_type:
        form = await request.form()
        upload = form.get("file")
        if upload is None or not hasattr(upload, "read"):
            raise AppError("Audio file required", 400)
        raw_bytes = await upload.read(MAX_AUDIO_BYTES + 1)
        if not raw_bytes or len(raw_bytes) > MAX_AUDIO_BYTES:
            raise AppError("Audio must be between 1 byte and 10 MB", 413)
        try:
            wav = inspect_wav(raw_bytes)
        except ValueError:
            raise AppError("Audio must be valid PCM16 WAV format (0.1–120 seconds)", 400) from None
        # BUG-02 FIX: pass raw seconds so reserve_credits divides by unit_size exactly once.
        units = max(1, math.ceil(wav.seconds))
        reservation = await reserve_credits(db, ws.account_id, "stt", units)
        try:
            out = await transcribe_audio(raw_bytes, agent.get("language_code") or "en")
            await finish_usage(db, ws.account_id, reservation.request_id, "stt", units, reservation.credits, 200)
            return JSONResponse({"text": out["text"], "seconds": wav.seconds})
        except Exception as exc:
            await finish_usage(
                db, ws.account_id, reservation.request_id, "stt", units, reservation.credits, 503,
                failure_reason=str(exc)[:180],
            )
            raise

    data = await request.json()
    if not isinstance(data, dict):
        raise AppError("Invalid request", 400)
    action = str(data.get("action") or "chat")

    if action == "speak":
        speak_text = str(data.get("text") or "").strip()
        if not speak_text or len(speak_text) > 1500:
            raise AppError("Text must be 1–1500 characters", 400)
        # BUG-02 FIX: pass raw character count so reserve_credits divides by unit_size exactly once.
        units = len(speak_text)
        reservation = await reserve_credits(db, ws.account_id, "tts", units)
        try:
            audio = await synthesize_speech(
                speak_text, agent.get("voice_id") or "default", agent.get("language_code") or "en"
            )
            await finish_usage(db, ws.account_id, reservation.request_id, "tts", units, reservation.credits, 200)
            return Response(
                content=audio,
                media_type="audio/wav",
                headers={"Cache-Control": "no-store"},
            )
        except Exception as exc:
            await finish_usage(
                db, ws.account_id, reservation.request_id, "tts", units, reservation.credits, 503,
                failure_reason=str(exc)[:180],
            )
            raise

    if agent.get("interaction_mode") == "voice":
        raise ForbiddenError("Use a voice call to test this agent")
    text_input = str(data.get("text") or "").strip()
    session_token = data.get("sessionToken") if isinstance(data.get("sessionToken"), str) else None
    reply = await agent_chat(db, agent, text_input, session_token)
    return JSONResponse(reply, headers={"Cache-Control": "no-store"})

class PreviewBody(BaseModel):
    text: str = Field(min_length=1, max_length=300)
    voice: str
    speed: float = Field(default=1, ge=0.8, le=1.2)


@router.post("/preview", dependencies=[Depends(require_safe_origin)])
async def preview_voice(
    body: PreviewBody,
    ws: WorkspaceContext = Depends(workspace_roles("owner", "admin", "developer")),
    db: AsyncSession = Depends(get_db),
) -> Response:
    if body.voice not in {"af_heart", "af_bella", "am_adam", "hf_alpha", "hm_omega", "bf_emma", "bm_george"}:
        raise AppError("Choose a supported voice", 400)
    if not get_settings().voice_ready:
        raise ServiceUnavailableError("Studio voice previews are offline")
    units = len(body.text)
    held = await reserve_credits(db, ws.account_id, "tts", units)
    try:
        audio = await synthesize_speech(body.text, body.voice, "hi" if body.voice.startswith("h") else "en", speed=body.speed)
    except Exception:
        await finish_usage(db, ws.account_id, held.request_id, "tts", units, 0, 503)
        raise
    await finish_usage(db, ws.account_id, held.request_id, "tts", units, held.credits, 200)
    return Response(content=audio, media_type="audio/wav", headers={"Cache-Control": "no-store"})
