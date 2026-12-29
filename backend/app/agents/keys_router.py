"""Tenant-scoped API key issuance, listing, and revocation."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import WorkspaceContext, require_safe_origin, workspace_roles
from app.core.exceptions import AppError, NotFoundError
from app.core.security import generate_api_key, valid_uuid
from app.database.session import SCHEMA, get_db

router = APIRouter(prefix="/api/console/keys", tags=["console-keys"])

ALLOWED_SCOPES = {"agents:read", "agents:write", "audio:write", "usage:read"}


class CreateKeyBody(BaseModel):
    label: str = ""
    scopes: list[str] = []


@router.get("")
async def list_keys(
    ws: WorkspaceContext = Depends(workspace_roles("owner", "admin", "developer", "viewer")),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    rows = (
        await db.execute(
            text(
                f"""
                SELECT id::text, label, key_prefix, scopes,
                       expires_at::text, revoked_at::text, created_at::text
                FROM {SCHEMA}.vachaspati_api_keys
                WHERE account_id = :aid
                ORDER BY created_at DESC LIMIT 100
                """
            ),
            {"aid": ws.account_id},
        )
    ).mappings().all()
    return JSONResponse({"keys": [dict(r) for r in rows]}, headers={"Cache-Control": "no-store"})


@router.post("", dependencies=[Depends(require_safe_origin)])
async def issue_key(
    body: CreateKeyBody,
    ws: WorkspaceContext = Depends(workspace_roles("owner", "admin", "developer")),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    label = body.label.strip()
    if not label or len(label) > 80 or not body.scopes:
        raise AppError("Invalid key label or scopes", 400)
    if any(scope not in ALLOWED_SCOPES for scope in body.scopes):
        raise AppError("Invalid key label or scopes", 400)
    deduped_scopes = sorted(set(body.scopes))
    secret, prefix, key_hash = generate_api_key()

    key_id = (
        await db.execute(
            text(
                f"""
                INSERT INTO {SCHEMA}.vachaspati_api_keys (account_id, label, key_prefix, key_hash, scopes)
                VALUES (:aid, :label, :prefix, :hash, CAST(:scopes AS text[]))
                RETURNING id::text
                """
            ),
            {
                "aid": ws.account_id,
                "label": label,
                "prefix": prefix,
                "hash": key_hash,
                "scopes": deduped_scopes,
            },
        )
    ).scalar_one()
    await db.commit()
    return JSONResponse(
        {
            "key": secret,
            "id": key_id,
            "prefix": prefix,
            "notice": "Store this key securely. It will never be shown again.",
        },
        status_code=201,
        headers={"Cache-Control": "no-store"},
    )


@router.delete("/{key_id}", dependencies=[Depends(require_safe_origin)])
async def revoke_key(
    key_id: str,
    ws: WorkspaceContext = Depends(workspace_roles("owner", "admin")),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    if not valid_uuid(key_id):
        raise AppError("Invalid key ID", 400)
    res = await db.execute(
        text(
            f"""
            UPDATE {SCHEMA}.vachaspati_api_keys
            SET revoked_at = now()
            WHERE id = :id AND account_id = :aid AND revoked_at IS NULL
            RETURNING id
            """
        ),
        {"id": key_id, "aid": ws.account_id},
    )
    if res.first() is None:
        raise NotFoundError("Key not found")
    await db.commit()
    return JSONResponse({"ok": True})
