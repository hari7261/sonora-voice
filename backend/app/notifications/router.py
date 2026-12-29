"""Announcements and customer notifications (fixes SEC-01 by filtering internal incidents)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import WorkspaceContext, require_safe_origin, workspace_roles
from app.core.exceptions import AppError, NotFoundError
from app.core.security import valid_uuid
from app.database.session import SCHEMA, get_db

router = APIRouter(tags=["notifications"])


async def _fetch_notifications_for_user(db: AsyncSession, user_id: str) -> dict[str, Any]:
    items = (
        await db.execute(
            text(
                f"""
                SELECT
                  n.id::text,
                  n.source_type || ':' || n.id::text AS key,
                  n.source_type,
                  n.title,
                  n.content,
                  n.category,
                  n.status,
                  n.created_at::text,
                  n.updated_at::text,
                  (r.read_at IS NOT NULL) AS read,
                  r.read_at::text
                FROM (
                  SELECT a.id, 'announcement'::text AS source_type, a.title, a.content,
                         a.audience AS category, 'published'::text AS status,
                         a.created_at, a.updated_at
                  FROM {SCHEMA}.vachaspati_announcements a
                  WHERE a.published = true
                  UNION ALL
                  SELECT i.id, 'incident'::text AS source_type, i.title, i.details AS content,
                         i.severity AS category, i.status, i.created_at,
                         COALESCE(i.resolved_at, i.created_at) AS updated_at
                  FROM {SCHEMA}.vachaspati_service_incidents i
                  WHERE i.public_visible = true
                ) n
                LEFT JOIN {SCHEMA}.vachaspati_notification_reads r
                  ON r.user_id = :uid AND r.source_type = n.source_type AND r.source_id = n.id
                ORDER BY n.created_at DESC
                LIMIT 50
                """
            ),
            {"uid": user_id},
        )
    ).mappings().all()

    unread = int(
        (
            await db.execute(
                text(
                    f"""
                    SELECT (
                      (SELECT count(*) FROM {SCHEMA}.vachaspati_announcements a
                       WHERE a.published = true
                         AND NOT EXISTS (
                           SELECT 1 FROM {SCHEMA}.vachaspati_notification_reads r
                           WHERE r.user_id = :uid AND r.source_type = 'announcement' AND r.source_id = a.id
                         ))
                      +
                      (SELECT count(*) FROM {SCHEMA}.vachaspati_service_incidents i
                       WHERE i.public_visible = true
                         AND NOT EXISTS (
                           SELECT 1 FROM {SCHEMA}.vachaspati_notification_reads r
                           WHERE r.user_id = :uid AND r.source_type = 'incident' AND r.source_id = i.id
                         ))
                    )
                    """
                ),
                {"uid": user_id},
            )
        ).scalar_one()
    )
    return {"notifications": [dict(i) for i in items], "unread_count": unread}


@router.get("/api/public/announcements")
async def public_announcements(db: AsyncSession = Depends(get_db)) -> JSONResponse:
    rows = (
        await db.execute(
            text(
                f"""
                SELECT id::text, title, content, audience, created_at::text
                FROM {SCHEMA}.vachaspati_announcements
                WHERE published = true
                ORDER BY created_at DESC LIMIT 10
                """
            )
        )
    ).mappings().all()
    return JSONResponse(
        {"announcements": [dict(r) for r in rows]},
        headers={"Cache-Control": "public, max-age=30"},
    )


@router.get("/api/console/notifications")
async def list_notifications(
    ws: WorkspaceContext = Depends(workspace_roles("owner", "admin", "developer", "viewer")),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    data = await _fetch_notifications_for_user(db, ws.user_id)
    return JSONResponse(data, headers={"Cache-Control": "no-store"})


@router.post("/api/console/notifications", dependencies=[Depends(require_safe_origin)])
async def mark_notifications_read(
    request: Request,
    ws: WorkspaceContext = Depends(workspace_roles("owner", "admin", "developer", "viewer")),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    body = await request.json()
    if not isinstance(body, dict):
        raise AppError("Invalid request", 400)

    if body.get("markAll") is True:
        await db.execute(
            text(
                f"""
                INSERT INTO {SCHEMA}.vachaspati_notification_reads (user_id, source_type, source_id)
                SELECT CAST(:uid AS uuid), src.source_type, src.id
                FROM (
                  SELECT 'announcement'::text AS source_type, a.id
                  FROM {SCHEMA}.vachaspati_announcements a WHERE a.published = true
                  UNION ALL
                  SELECT 'incident'::text AS source_type, i.id
                  FROM {SCHEMA}.vachaspati_service_incidents i WHERE i.public_visible = true
                ) src
                ON CONFLICT (user_id, source_type, source_id) DO NOTHING
                """
            ),
            {"uid": ws.user_id},
        )
    else:
        source_type = body.get("sourceType")
        item_id = body.get("id")
        if source_type not in ("announcement", "incident") or not valid_uuid(item_id):
            raise AppError("Valid notification sourceType and id required", 400)
        if source_type == "announcement":
            exists = (
                await db.execute(
                    text(
                        f"SELECT 1 FROM {SCHEMA}.vachaspati_announcements WHERE id = :id AND published = true"
                    ),
                    {"id": item_id},
                )
            ).first()
        else:
            exists = (
                await db.execute(
                    text(
                        f"SELECT 1 FROM {SCHEMA}.vachaspati_service_incidents WHERE id = :id AND public_visible = true"
                    ),
                    {"id": item_id},
                )
            ).first()
        if not exists:
            raise NotFoundError("Notification not found")
        await db.execute(
            text(
                f"""
                INSERT INTO {SCHEMA}.vachaspati_notification_reads (user_id, source_type, source_id)
                VALUES (:uid, :stype, :sid)
                ON CONFLICT (user_id, source_type, source_id) DO NOTHING
                """
            ),
            {"uid": ws.user_id, "stype": source_type, "sid": item_id},
        )

    await db.commit()
    updated = await _fetch_notifications_for_user(db, ws.user_id)
    return JSONResponse(
        {"ok": True, "unread_count": updated["unread_count"]},
        headers={"Cache-Control": "no-store"},
    )
