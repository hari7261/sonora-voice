"""Authoritative agent runtime: conversation persistence, RAG retrieval injection, LLM failover, and metering."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.service import get_platform_flag
from app.core.config import get_settings
from app.core.exceptions import AppError, AuthError, ServiceUnavailableError
from app.core.security import TOKEN_43_RE, generate_token, host_allowed, sha256_hex
from app.credits.service import finish_usage, reserve_credits
from app.database.session import SCHEMA
from app.providers.openrouter import generate_reply, stream_reply
from app.providers.openrouter_utils import (
    build_agent_system_prompt,
    is_openrouter_model_id,
    normalize_chat_history,
    sanitize_assistant_text,
)


def default_agent_model() -> str:
    configured = get_settings().openrouter_default_model.strip()
    if configured and is_openrouter_model_id(configured):
        return configured
    return "nvidia/nemotron-3.5-lightning:free"


async def get_account_agent(db: AsyncSession, account_id: str, agent_id: str) -> dict[str, Any] | None:
    row = (
        await db.execute(
            text(
                f"""
                SELECT id::text, account_id::text, name, avatar_emoji, instructions, status,
                       language_code, voice_id, call_preferences, llm_model, greeting, accent_color, interaction_mode
                FROM {SCHEMA}.vachaspati_agents
                WHERE account_id = :aid AND id = :id
                LIMIT 1
                """
            ),
            {"aid": account_id, "id": agent_id},
        )
    ).mappings().first()
    return dict(row) if row else None


async def get_public_agent(db: AsyncSession, agent_id: str, origin: str) -> dict[str, Any] | None:
    row = (
        await db.execute(
            text(
                f"""
                SELECT a.id::text, a.account_id::text, a.name, a.avatar_emoji, a.instructions,
                       a.greeting, a.llm_model, a.status, a.language_code, a.voice_id, a.call_preferences,
                       a.accent_color, a.interaction_mode,
                       ARRAY(SELECT domain FROM {SCHEMA}.vachaspati_agent_domains WHERE agent_id = a.id) AS domains
                FROM {SCHEMA}.vachaspati_agents a
                WHERE a.id = :id AND a.status = 'active'
                LIMIT 1
                """
            ),
            {"id": agent_id},
        )
    ).mappings().first()
    if not row:
        return None
    agent = dict(row)
    return agent if host_allowed(origin, list(agent.get("domains") or [])) else None


async def resolve_conversation(
    db: AsyncSession, agent_id: str, session_token: str | None
) -> tuple[str, str]:
    if session_token:
        if not TOKEN_43_RE.match(session_token):
            raise AuthError("INVALID_SESSION", status_code=401)
        row = (
            await db.execute(
                text(
                    f"""
                    SELECT id::text FROM {SCHEMA}.vachaspati_conversations
                    WHERE agent_id = :aid AND session_token_hash = :th AND ended_at IS NULL
                    LIMIT 1
                    """
                ),
                {"aid": agent_id, "th": sha256_hex(session_token)},
            )
        ).first()
        if not row:
            raise AuthError("INVALID_SESSION", status_code=401)
        return str(row[0]), session_token

    token = generate_token(32)
    conv_id = (
        await db.execute(
            text(
                f"""
                INSERT INTO {SCHEMA}.vachaspati_conversations (agent_id, session_token_hash)
                VALUES (:aid, :th)
                RETURNING id::text
                """
            ),
            {"aid": agent_id, "th": sha256_hex(token)},
        )
    ).scalar_one()
    await db.commit()
    return str(conv_id), token


async def retrieve_agent_knowledge(
    db: AsyncSession, account_id: str, agent_id: str, query: str, limit: int = 4
) -> list[str]:
    """Tenant-scoped PostgreSQL full-text RAG retrieval fenced strictly to assigned sources."""
    try:
        rows = (
            await db.execute(
                text(
                    f"""
                    SELECT c.content
                    FROM {SCHEMA}.vachaspati_knowledge_chunks c
                    JOIN {SCHEMA}.vachaspati_agent_knowledge ak ON ak.source_id = c.source_id
                    JOIN {SCHEMA}.vachaspati_knowledge_sources s ON s.id = c.source_id
                    WHERE ak.agent_id = :agent_id
                      AND c.account_id = :account_id
                      AND s.account_id = :account_id
                      AND s.status = 'ready'
                      AND c.search_vector @@ plainto_tsquery('english', :q)
                    ORDER BY ts_rank(c.search_vector, plainto_tsquery('english', :q)) DESC
                    LIMIT :lim
                    """
                ),
                {"agent_id": agent_id, "account_id": account_id, "q": query[:500], "lim": limit},
            )
        ).all()
        return [str(r[0]) for r in rows]
    except Exception:
        return []


async def agent_chat(
    db: AsyncSession, agent: dict[str, Any], message_text: str, session_token: str | None = None
) -> dict[str, Any]:
    trimmed = message_text.strip()
    if not trimmed or len(trimmed) > 3000:
        raise AppError("Message must be 1–3000 characters", 400)

    if await get_platform_flag(db, "maintenance_mode", False):
        raise ServiceUnavailableError("PLATFORM_MAINTENANCE")

    conv_id, active_token = await resolve_conversation(db, agent["id"], session_token)
    resolved_model = (
        agent.get("llm_model")
        if is_openrouter_model_id(agent.get("llm_model"))
        else default_agent_model()
    )

    raw_history: list[dict[str, str]] = []
    if session_token:
        hist_rows = (
            await db.execute(
                text(
                    f"""
                    SELECT role, content
                    FROM {SCHEMA}.vachaspati_messages
                    WHERE conversation_id = :cid AND role IN ('user', 'assistant')
                    ORDER BY created_at DESC, id DESC
                    LIMIT 30
                    """
                ),
                {"cid": conv_id},
            )
        ).mappings().all()
        raw_history = [dict(r) for r in reversed(hist_rows)]

    turns = normalize_chat_history([*raw_history, {"role": "user", "content": trimmed}], max_chars=16000)
    rag_chunks = await retrieve_agent_knowledge(db, agent["account_id"], agent["id"], trimmed)
    system_prompt = build_agent_system_prompt(
        name=agent.get("name") or "",
        instructions=agent.get("instructions") or "",
        greeting=agent.get("greeting") or "",
        voice_mode="voice" in str(agent.get("interaction_mode") or ""),
        retrieved_context=rag_chunks,
    )
    context = [{"role": "system", "content": system_prompt}, *turns]

    reservation = await reserve_credits(db, agent["account_id"], "agent", 1)
    try:
        answer = await generate_reply(db, str(resolved_model), context)
        await db.execute(
            text(
                f"""
                INSERT INTO {SCHEMA}.vachaspati_messages (conversation_id, role, content)
                VALUES (:cid, 'user', :ucontent)
                """
            ),
            {"cid": conv_id, "ucontent": trimmed},
        )
        await db.execute(
            text(
                f"""
                INSERT INTO {SCHEMA}.vachaspati_messages (conversation_id, role, content, provider_model_id)
                VALUES (:cid, 'assistant', :acontent, :pmid)
                """
            ),
            {"cid": conv_id, "acontent": answer.text, "pmid": answer.model_used},
        )
        await finish_usage(
            db,
            agent["account_id"],
            reservation.request_id,
            "agent",
            1,
            reservation.credits,
            200,
            provider_model_id=answer.model_used,
        )
        return {
            "text": answer.text,
            "modelUsed": answer.model_used,
            "sessionToken": active_token,
            "conversationId": conv_id,
        }
    except Exception as exc:
        await finish_usage(
            db,
            agent["account_id"],
            reservation.request_id,
            "agent",
            1,
            reservation.credits,
            503,
            failure_reason=str(exc)[:180],
        )
        raise


async def agent_chat_stream(
    db: AsyncSession, agent: dict[str, Any], message_text: str, session_token: str | None = None
) -> tuple[str, str, AsyncIterator[str]]:
    """Prepare a streaming SSE chat turn with atomic credit reservation and settlement."""
    trimmed = message_text.strip()
    if not trimmed or len(trimmed) > 3000:
        raise AppError("Message must be 1–3000 characters", 400)
    if await get_platform_flag(db, "maintenance_mode", False):
        raise ServiceUnavailableError("PLATFORM_MAINTENANCE")

    conv_id, active_token = await resolve_conversation(db, agent["id"], session_token)
    resolved_model = (
        agent.get("llm_model")
        if is_openrouter_model_id(agent.get("llm_model"))
        else default_agent_model()
    )
    raw_history: list[dict[str, str]] = []
    if session_token:
        hist_rows = (
            await db.execute(
                text(
                    f"""
                    SELECT role, content
                    FROM {SCHEMA}.vachaspati_messages
                    WHERE conversation_id = :cid AND role IN ('user', 'assistant')
                    ORDER BY created_at DESC, id DESC
                    LIMIT 30
                    """
                ),
                {"cid": conv_id},
            )
        ).mappings().all()
        raw_history = [dict(r) for r in reversed(hist_rows)]

    turns = normalize_chat_history([*raw_history, {"role": "user", "content": trimmed}], max_chars=16000)
    rag_chunks = await retrieve_agent_knowledge(db, agent["account_id"], agent["id"], trimmed)
    system_prompt = build_agent_system_prompt(
        name=agent.get("name") or "",
        instructions=agent.get("instructions") or "",
        greeting=agent.get("greeting") or "",
        voice_mode="voice" in str(agent.get("interaction_mode") or ""),
        retrieved_context=rag_chunks,
    )
    context = [{"role": "system", "content": system_prompt}, *turns]
    reservation = await reserve_credits(db, agent["account_id"], "agent", 1)

    async def _gen() -> AsyncIterator[str]:
        collected: list[str] = []
        try:
            async for delta in stream_reply(db, str(resolved_model), context):
                collected.append(delta)
                yield delta
            final_text = sanitize_assistant_text("".join(collected))
            await db.execute(
                text(
                    f"INSERT INTO {SCHEMA}.vachaspati_messages (conversation_id, role, content) VALUES (:cid, 'user', :u)"
                ),
                {"cid": conv_id, "u": trimmed},
            )
            await db.execute(
                text(
                    f"INSERT INTO {SCHEMA}.vachaspati_messages (conversation_id, role, content, provider_model_id) VALUES (:cid, 'assistant', :a, :m)"
                ),
                {"cid": conv_id, "a": final_text, "m": str(resolved_model)},
            )
            await finish_usage(
                db,
                agent["account_id"],
                reservation.request_id,
                "agent",
                1,
                reservation.credits,
                200,
                provider_model_id=str(resolved_model),
            )
        except Exception as exc:
            await finish_usage(
                db,
                agent["account_id"],
                reservation.request_id,
                "agent",
                1,
                reservation.credits,
                503,
                failure_reason=str(exc)[:180],
            )
            raise

    return conv_id, active_token, _gen()
