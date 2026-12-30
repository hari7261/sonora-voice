"""Tenant-scoped customer support ticket endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import WorkspaceContext, require_safe_origin, workspace_roles
from app.core.exceptions import AppError, NotFoundError
from app.core.security import valid_uuid
from app.database.session import SCHEMA, get_db

router = APIRouter(prefix="/api/support/tickets", tags=["support"])

VALID_CATEGORIES = {"billing", "account", "voice", "agent", "api", "other"}


class CreateTicketBody(BaseModel):
    subject: str = ""
    category: str = ""
    message: str = ""


class ReplyTicketBody(BaseModel):
    message: str = ""


@router.get("")
async def list_tickets(
    ws: WorkspaceContext = Depends(workspace_roles("owner", "admin", "developer", "viewer")),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    rows = (
        await db.execute(
            text(
                f"""
                SELECT id::text, subject, category, priority, status, created_at::text, updated_at::text
                FROM {SCHEMA}.vachaspati_support_tickets
                WHERE account_id = :aid
                ORDER BY updated_at DESC LIMIT 100
                """
            ),
            {"aid": ws.account_id},
        )
    ).mappings().all()
    return JSONResponse({"tickets": [dict(r) for r in rows]}, headers={"Cache-Control": "no-store"})


@router.post("", dependencies=[Depends(require_safe_origin)])
async def create_ticket(
    body: CreateTicketBody,
    ws: WorkspaceContext = Depends(workspace_roles("owner", "admin", "developer", "viewer")),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    subject = body.subject.strip()
    message = body.message.strip()
    category = body.category.strip()
    if (
        len(subject) < 4
        or len(subject) > 200
        or len(message) < 5
        or len(message) > 10000
        or category not in VALID_CATEGORIES
    ):
        raise AppError("Invalid support request", 400)

    recent_count = int(
        (
            await db.execute(
                text(
                    f"""
                    SELECT count(*) FROM {SCHEMA}.vachaspati_support_tickets
                    WHERE opened_by = :uid AND created_at > now() - interval '1 hour'
                    """
                ),
                {"uid": ws.user_id},
            )
        ).scalar_one()
    )
    if recent_count >= 8:
        raise AppError("Too many support requests", 429)

    ticket_id = (
        await db.execute(
            text(
                f"""
                INSERT INTO {SCHEMA}.vachaspati_support_tickets (account_id, opened_by, subject, category)
                VALUES (:aid, :uid, :subj, :cat)
                RETURNING id::text
                """
            ),
            {"aid": ws.account_id, "uid": ws.user_id, "subj": subject, "cat": category},
        )
    ).scalar_one()
    await db.execute(
        text(
            f"""
            INSERT INTO {SCHEMA}.vachaspati_support_messages (ticket_id, author_id, content)
            VALUES (:tid, :uid, :msg)
            """
        ),
        {"tid": ticket_id, "uid": ws.user_id, "msg": message},
    )
    await db.commit()
    return JSONResponse({"id": ticket_id, "status": "open"}, status_code=201)


@router.get("/{ticket_id}")
async def get_ticket(
    ticket_id: str,
    ws: WorkspaceContext = Depends(workspace_roles("owner", "admin", "developer", "viewer")),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    if not valid_uuid(ticket_id):
        raise AppError("Invalid ticket ID", 400)
    ticket = (
        await db.execute(
            text(
                f"""
                SELECT id::text, subject, category, status, priority, created_at::text, updated_at::text
                FROM {SCHEMA}.vachaspati_support_tickets
                WHERE id = :tid AND account_id = :aid
                """
            ),
            {"tid": ticket_id, "aid": ws.account_id},
        )
    ).mappings().first()
    if not ticket:
        raise NotFoundError("Ticket not found")

    messages = (
        await db.execute(
            text(
                f"""
                SELECT m.id::text, m.author_id::text, u.display_name, m.content, m.created_at::text
                FROM {SCHEMA}.vachaspati_support_messages m
                JOIN {SCHEMA}.vachaspati_users u ON u.id = m.author_id
                WHERE m.ticket_id = :tid AND m.internal = false
                ORDER BY m.created_at ASC LIMIT 200
                """
            ),
            {"tid": ticket_id},
        )
    ).mappings().all()
    return JSONResponse({"ticket": dict(ticket), "messages": [dict(m) for m in messages]})


@router.post("/{ticket_id}", dependencies=[Depends(require_safe_origin)])
async def reply_ticket(
    ticket_id: str,
    body: ReplyTicketBody,
    ws: WorkspaceContext = Depends(workspace_roles("owner", "admin", "developer", "viewer")),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    if not valid_uuid(ticket_id):
        raise AppError("Invalid ticket ID", 400)
    message = body.message.strip()
    if not message or len(message) > 10000:
        raise AppError("Invalid reply", 400)
    updated = (
        await db.execute(
            text(
                f"""
                UPDATE {SCHEMA}.vachaspati_support_tickets
                SET updated_at = now(), status = 'open'
                WHERE id = :tid AND account_id = :aid AND status <> 'closed'
                RETURNING id
                """
            ),
            {"tid": ticket_id, "aid": ws.account_id},
        )
    ).first()
    if not updated:
        raise NotFoundError("Ticket not found or closed")
    await db.execute(
        text(
            f"""
            INSERT INTO {SCHEMA}.vachaspati_support_messages (ticket_id, author_id, content)
            VALUES (:tid, :uid, :msg)
            """
        ),
        {"tid": ticket_id, "uid": ws.user_id, "msg": message},
    )
    await db.commit()
    return JSONResponse({"ok": True})
