"""Usage and credit balance reporting endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import WorkspaceContext, workspace_roles
from app.credits.service import get_credit_balance
from app.database.session import SCHEMA, get_db

router = APIRouter(prefix="/api/console/usage", tags=["usage"])


@router.get("")
async def get_usage(
    ws: WorkspaceContext = Depends(workspace_roles("owner", "admin", "developer", "viewer")),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    balance = await get_credit_balance(db, ws.account_id)
    rows = (
        await db.execute(
            text(
                f"""
                SELECT request_id, units, credits, status_code, provider_model_id, created_at::text
                FROM {SCHEMA}.vachaspati_api_usage
                WHERE account_id = :aid
                ORDER BY created_at DESC LIMIT 50
                """
            ),
            {"aid": ws.account_id},
        )
    ).mappings().all()
    return JSONResponse(
        {"balance": balance, "usage": [dict(r) for r in rows]},
        headers={"Cache-Control": "no-store"},
    )
