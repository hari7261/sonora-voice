"""Modular Knowledge Base (RAG) ingestion/retrieval and controlled Agent Tools with SSRF protection."""

from __future__ import annotations

import hashlib
import json
import re
import time
from typing import Any

import httpx
from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import WorkspaceContext, require_safe_origin, workspace_roles
from app.conversations.runtime import get_account_agent
from app.core.exceptions import AppError, NotFoundError
from app.core.security import is_safe_external_url, valid_uuid
from app.database.session import SCHEMA, get_db

router = APIRouter(tags=["knowledge-and-tools"])

_TOOL_NAME_RE = re.compile(r"^[a-zA-Z0-9_-]{2,64}$")


def chunk_text(raw: str, max_chars: int = 800, overlap: int = 120) -> list[str]:
    """Deterministic paragraph-aware text chunker with bounded overlap."""
    cleaned = raw.strip()
    if not cleaned:
        return []
    if len(cleaned) <= max_chars:
        return [cleaned]
    chunks: list[str] = []
    start = 0
    while start < len(cleaned):
        end = min(len(cleaned), start + max_chars)
        if end < len(cleaned):
            split_at = cleaned.rfind("\n\n", start + max_chars // 2, end)
            if split_at == -1:
                split_at = cleaned.rfind(". ", start + max_chars // 2, end)
            if split_at != -1:
                end = split_at + 1
        piece = cleaned[start:end].strip()
        if piece:
            chunks.append(piece)
        if end >= len(cleaned):
            break
        start = max(start + 1, end - overlap)
    return chunks


class CreateKnowledgeBody(BaseModel):
    name: str = ""
    sourceType: str = "text"
    content: str = ""
    agentIds: list[str] = []


class SearchKnowledgeBody(BaseModel):
    query: str = ""
    limit: int = 5


class CreateToolBody(BaseModel):
    name: str = ""
    description: str = ""
    endpointUrl: str = ""
    httpMethod: str = "POST"
    inputSchema: dict[str, Any] = {}
    permissionScope: str = "external_read"
    requiresConfirmation: bool = False
    timeoutMs: int = 5000


class ExecuteToolBody(BaseModel):
    arguments: dict[str, Any] = {}
    confirmed: bool = False
    conversationId: str | None = None


@router.get("/api/console/knowledge")
async def list_knowledge_sources(
    ws: WorkspaceContext = Depends(workspace_roles("owner", "admin", "developer", "viewer")),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    rows = (
        await db.execute(
            text(
                f"""
                SELECT id::text, name, source_type, status, chunk_count, error_message,
                       created_at::text, updated_at::text
                FROM {SCHEMA}.vachaspati_knowledge_sources
                WHERE account_id = :aid
                ORDER BY created_at DESC LIMIT 100
                """
            ),
            {"aid": ws.account_id},
        )
    ).mappings().all()
    return JSONResponse({"sources": [dict(r) for r in rows]}, headers={"Cache-Control": "no-store"})


@router.post("/api/console/knowledge", dependencies=[Depends(require_safe_origin)])
async def create_knowledge_source(
    body: CreateKnowledgeBody,
    ws: WorkspaceContext = Depends(workspace_roles("owner", "admin", "developer")),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    name = body.name.strip()
    content = body.content.strip()
    if not name or len(name) > 160 or body.sourceType not in ("text", "markdown"):
        raise AppError("Provide a valid name and supported sourceType (text or markdown)", 400)
    if not content or len(content) > 200_000:
        raise AppError("Content must be 1–200,000 characters", 400)

    chunks = chunk_text(content)
    content_hash = hashlib.sha256(content.encode("utf-8")).hexdigest()
    source_id = (
        await db.execute(
            text(
                f"""
                INSERT INTO {SCHEMA}.vachaspati_knowledge_sources
                  (account_id, name, source_type, status, content_hash, chunk_count, created_by)
                VALUES (:aid, :name, :stype, 'ready', :chash, :cnt, :uid)
                RETURNING id::text
                """
            ),
            {
                "aid": ws.account_id,
                "name": name,
                "stype": body.sourceType,
                "chash": content_hash,
                "cnt": len(chunks),
                "uid": ws.user_id,
            },
        )
    ).scalar_one()

    for idx, chunk in enumerate(chunks):
        await db.execute(
            text(
                f"""
                INSERT INTO {SCHEMA}.vachaspati_knowledge_chunks
                  (source_id, account_id, chunk_index, content, token_estimate)
                VALUES (:sid, :aid, :idx, :content, :tok)
                """
            ),
            {
                "sid": source_id,
                "aid": ws.account_id,
                "idx": idx,
                "content": chunk,
                "tok": max(1, len(chunk) // 4),
            },
        )

    for aid in body.agentIds:
        if not valid_uuid(aid):
            continue
        owned = await get_account_agent(db, ws.account_id, aid)
        if owned:
            await db.execute(
                text(
                    f"""
                    INSERT INTO {SCHEMA}.vachaspati_agent_knowledge (agent_id, source_id)
                    VALUES (:agid, :sid) ON CONFLICT DO NOTHING
                    """
                ),
                {"agid": aid, "sid": source_id},
            )
    await db.commit()
    return JSONResponse(
        {"id": source_id, "status": "ready", "chunk_count": len(chunks)},
        status_code=201,
    )


@router.get("/api/console/knowledge/{source_id}")
async def get_knowledge_source(
    source_id: str,
    ws: WorkspaceContext = Depends(workspace_roles("owner", "admin", "developer", "viewer")),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    if not valid_uuid(source_id):
        raise AppError("Invalid source ID", 400)
    src = (
        await db.execute(
            text(
                f"""
                SELECT id::text, name, source_type, status, chunk_count, error_message, created_at::text
                FROM {SCHEMA}.vachaspati_knowledge_sources
                WHERE id = :id AND account_id = :aid
                """
            ),
            {"id": source_id, "aid": ws.account_id},
        )
    ).mappings().first()
    if not src:
        raise NotFoundError("Knowledge source not found")
    return JSONResponse({"source": dict(src)})


@router.delete("/api/console/knowledge/{source_id}", dependencies=[Depends(require_safe_origin)])
async def delete_knowledge_source(
    source_id: str,
    ws: WorkspaceContext = Depends(workspace_roles("owner", "admin")),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    if not valid_uuid(source_id):
        raise AppError("Invalid source ID", 400)
    res = await db.execute(
        text(
            f"""
            DELETE FROM {SCHEMA}.vachaspati_knowledge_sources
            WHERE id = :id AND account_id = :aid RETURNING id
            """
        ),
        {"id": source_id, "aid": ws.account_id},
    )
    if res.first() is None:
        raise NotFoundError("Knowledge source not found")
    await db.commit()
    return JSONResponse({"ok": True})


@router.post("/api/console/knowledge/{source_id}/search", dependencies=[Depends(require_safe_origin)])
async def search_knowledge_source(
    source_id: str,
    body: SearchKnowledgeBody,
    ws: WorkspaceContext = Depends(workspace_roles("owner", "admin", "developer", "viewer")),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    if not valid_uuid(source_id):
        raise AppError("Invalid source ID", 400)
    query = body.query.strip()
    if not query or len(query) > 500:
        raise AppError("Query must be 1–500 characters", 400)
    lim = max(1, min(20, body.limit))
    rows = (
        await db.execute(
            text(
                f"""
                SELECT chunk_index, content, ts_rank(search_vector, plainto_tsquery('english', :q)) AS score
                FROM {SCHEMA}.vachaspati_knowledge_chunks
                WHERE source_id = :sid AND account_id = :aid
                  AND search_vector @@ plainto_tsquery('english', :q)
                ORDER BY score DESC
                LIMIT :lim
                """
            ),
            {"sid": source_id, "aid": ws.account_id, "q": query, "lim": lim},
        )
    ).mappings().all()
    return JSONResponse({"results": [dict(r) for r in rows]})


# --- Controlled Agent Tools with SSRF guard & human confirmation gate ---

@router.get("/api/console/agents/{agent_id}/tools")
async def list_agent_tools(
    agent_id: str,
    ws: WorkspaceContext = Depends(workspace_roles("owner", "admin", "developer", "viewer")),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    if not valid_uuid(agent_id) or not await get_account_agent(db, ws.account_id, agent_id):
        raise NotFoundError("Agent not found")
    rows = (
        await db.execute(
            text(
                f"""
                SELECT id::text, name, description, endpoint_url, http_method, input_schema,
                       permission_scope, requires_confirmation, timeout_ms, enabled, created_at::text
                FROM {SCHEMA}.vachaspati_agent_tools
                WHERE agent_id = :agid AND account_id = :aid
                ORDER BY created_at DESC
                """
            ),
            {"agid": agent_id, "aid": ws.account_id},
        )
    ).mappings().all()
    return JSONResponse({"tools": [dict(r) for r in rows]})


@router.post("/api/console/agents/{agent_id}/tools", dependencies=[Depends(require_safe_origin)])
async def create_agent_tool(
    agent_id: str,
    body: CreateToolBody,
    ws: WorkspaceContext = Depends(workspace_roles("owner", "admin", "developer")),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    if not valid_uuid(agent_id) or not await get_account_agent(db, ws.account_id, agent_id):
        raise NotFoundError("Agent not found")
    if not _TOOL_NAME_RE.match(body.name):
        raise AppError("Tool name must be 2–64 alphanumeric/hyphen/underscore chars", 400)
    if body.httpMethod not in ("GET", "POST"):
        raise AppError("httpMethod must be GET or POST", 400)
    if not (500 <= body.timeoutMs <= 15000):
        raise AppError("timeoutMs must be between 500 and 15000", 400)
    safe, reason = is_safe_external_url(body.endpointUrl, allow_resolve=False)
    if not safe:
        raise AppError(f"Blocked endpoint URL: {reason}", 400)

    tool_id = (
        await db.execute(
            text(
                f"""
                INSERT INTO {SCHEMA}.vachaspati_agent_tools
                  (account_id, agent_id, name, description, endpoint_url, http_method,
                   input_schema, permission_scope, requires_confirmation, timeout_ms)
                VALUES (:aid, :agid, :name, :desc, :url, :method, CAST(:schema AS jsonb), :scope, :confirm, :timeout)
                RETURNING id::text
                """
            ),
            {
                "aid": ws.account_id,
                "agid": agent_id,
                "name": body.name,
                "desc": body.description[:500],
                "url": body.endpointUrl,
                "method": body.httpMethod,
                "schema": json.dumps(body.inputSchema),
                "scope": body.permissionScope[:64],
                "confirm": body.requiresConfirmation,
                "timeout": body.timeoutMs,
            },
        )
    ).scalar_one()
    await db.commit()
    return JSONResponse({"id": tool_id}, status_code=201)


@router.post("/api/console/agents/{agent_id}/tools/{tool_id}/execute", dependencies=[Depends(require_safe_origin)])
async def execute_agent_tool(
    agent_id: str,
    tool_id: str,
    body: ExecuteToolBody,
    ws: WorkspaceContext = Depends(workspace_roles("owner", "admin", "developer")),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    if not valid_uuid(agent_id) or not valid_uuid(tool_id):
        raise AppError("Invalid identifier", 400)
    tool = (
        await db.execute(
            text(
                f"""
                SELECT id::text, name, endpoint_url, http_method, requires_confirmation, timeout_ms, enabled
                FROM {SCHEMA}.vachaspati_agent_tools
                WHERE id = :tid AND agent_id = :agid AND account_id = :aid
                """
            ),
            {"tid": tool_id, "agid": agent_id, "aid": ws.account_id},
        )
    ).mappings().first()
    if not tool or not tool["enabled"]:
        raise NotFoundError("Tool not found or disabled")

    if tool["requires_confirmation"] and not body.confirmed:
        await db.execute(
            text(
                f"""
                INSERT INTO {SCHEMA}.vachaspati_tool_executions (tool_id, account_id, agent_id, status)
                VALUES (:tid, :aid, :agid, 'pending_confirmation')
                """
            ),
            {"tid": tool_id, "aid": ws.account_id, "agid": agent_id},
        )
        await db.commit()
        return JSONResponse({"status": "pending_confirmation", "tool": tool["name"]}, status_code=202)

    safe, reason = is_safe_external_url(tool["endpoint_url"], allow_resolve=True)
    if not safe:
        await db.execute(
            text(
                f"""
                INSERT INTO {SCHEMA}.vachaspati_tool_executions (tool_id, account_id, agent_id, status, error_message)
                VALUES (:tid, :aid, :agid, 'blocked_ssrf', :err)
                """
            ),
            {"tid": tool_id, "aid": ws.account_id, "agid": agent_id, "err": reason[:250]},
        )
        await db.commit()
        raise AppError(f"Tool execution blocked by SSRF policy: {reason}", 403)

    started = time.monotonic()
    try:
        async with httpx.AsyncClient(timeout=int(tool["timeout_ms"]) / 1000.0, follow_redirects=False) as client:
            if tool["http_method"] == "GET":
                resp = await client.get(tool["endpoint_url"], params=body.arguments)
            else:
                resp = await client.post(tool["endpoint_url"], json=body.arguments)
        latency = int((time.monotonic() - started) * 1000)
        status_str = "succeeded" if resp.status_code < 400 else "failed"
        await db.execute(
            text(
                f"""
                INSERT INTO {SCHEMA}.vachaspati_tool_executions (tool_id, account_id, agent_id, status, http_status, latency_ms)
                VALUES (:tid, :aid, :agid, :st, :code, :lat)
                """
            ),
            {"tid": tool_id, "aid": ws.account_id, "agid": agent_id, "st": status_str, "code": resp.status_code, "lat": latency},
        )
        await db.commit()
        return JSONResponse({"status": status_str, "http_status": resp.status_code, "latency_ms": latency, "body": resp.text[:8192]})
    except httpx.TimeoutException:
        await db.execute(
            text(
                f"""
                INSERT INTO {SCHEMA}.vachaspati_tool_executions (tool_id, account_id, agent_id, status, error_message)
                VALUES (:tid, :aid, :agid, 'timeout', 'Request timed out')
                """
            ),
            {"tid": tool_id, "aid": ws.account_id, "agid": agent_id},
        )
        await db.commit()
        raise AppError("Tool execution timed out", 504) from None
