"""FastAPI authentication and authorization dependencies."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from fastapi import Depends, Request
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.service import get_session_user, safe_origin
from app.core.config import get_settings
from app.core.exceptions import AuthError, ForbiddenError
from app.core.security import API_KEY_RE, TOKEN_43_RE, sha256_hex, verify_internal_token
from app.database.session import SCHEMA, get_db

ADMIN_ROLES = ("superadmin", "operations", "support", "finance", "analyst")


@dataclass(frozen=True)
class WorkspaceContext:
    account_id: str
    role: str
    user_id: str


@dataclass(frozen=True)
class ApiKeyContext:
    account_id: str
    key_id: str
    scopes: list[str]


@dataclass(frozen=True)
class AdminContext:
    user_id: str
    role: str
    email: str
    display_name: str


def require_safe_origin(request: Request) -> None:
    if not safe_origin(request):
        raise ForbiddenError("Invalid origin")


async def require_internal_service(request: Request) -> None:
    token = request.headers.get("x-internal-service-token")
    if not verify_internal_token(token):
        raise AuthError("Invalid internal service credential", status_code=401)


async def get_current_user(
    request: Request, db: AsyncSession = Depends(get_db)
) -> dict[str, str] | None:
    token = request.cookies.get(get_settings().session_cookie_name)
    return await get_session_user(db, token)


async def require_workspace(
    request: Request,
    db: AsyncSession = Depends(get_db),
    roles: Iterable[str] = ("owner", "admin", "developer", "viewer"),
) -> WorkspaceContext:
    user = await get_current_user(request, db)
    if not user:
        raise AuthError("Unauthorized", status_code=401)
    role_list = list(roles)
    row = (
        await db.execute(
            text(
                f"""
                SELECT m.account_id::text, m.role
                FROM {SCHEMA}.vachaspati_account_members m
                WHERE m.user_id = :uid AND m.role = ANY(CAST(:roles AS text[]))
                ORDER BY CASE m.role
                  WHEN 'owner' THEN 0
                  WHEN 'admin' THEN 1
                  WHEN 'developer' THEN 2
                  ELSE 3
                END
                LIMIT 1
                """
            ),
            {"uid": user["id"], "roles": role_list},
        )
    ).mappings().first()
    if not row:
        raise AuthError("Unauthorized", status_code=401)
    return WorkspaceContext(account_id=row["account_id"], role=row["role"], user_id=user["id"])


def workspace_roles(*roles: str):
    async def _dep(request: Request, db: AsyncSession = Depends(get_db)) -> WorkspaceContext:
        return await require_workspace(request, db, roles=roles)

    return _dep


async def require_api_key(request: Request, db: AsyncSession, required_scope: str) -> ApiKeyContext:
    auth_header = request.headers.get("authorization", "")
    parts = auth_header.split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        raise AuthError(f"Valid {required_scope} API key required", status_code=401)
    token = parts[1].strip()
    if not API_KEY_RE.match(token):
        raise AuthError(f"Valid {required_scope} API key required", status_code=401)
    row = (
        await db.execute(
            text(
                f"""
                SELECT account_id::text, id::text AS key_id, scopes
                FROM {SCHEMA}.vachaspati_api_keys
                WHERE key_hash = :kh
                  AND revoked_at IS NULL
                  AND (expires_at IS NULL OR expires_at > now())
                LIMIT 1
                """
            ),
            {"kh": sha256_hex(token)},
        )
    ).mappings().first()
    if not row:
        raise AuthError(f"Valid {required_scope} API key required", status_code=401)
    scopes = list(row["scopes"] or [])
    if required_scope not in scopes and "*" not in scopes:
        raise ForbiddenError(f"API key missing required scope: {required_scope}")
    return ApiKeyContext(account_id=row["account_id"], key_id=row["key_id"], scopes=scopes)


def api_key_scope(required_scope: str):
    async def _dep(request: Request, db: AsyncSession = Depends(get_db)) -> ApiKeyContext:
        return await require_api_key(request, db, required_scope)

    return _dep


async def get_admin_from_session(request: Request, db: AsyncSession) -> AdminContext | None:
    token = request.cookies.get(get_settings().admin_cookie_name)
    if not token or not TOKEN_43_RE.match(token):
        return None
    row = (
        await db.execute(
            text(
                f"""
                SELECT s.user_id::text, ar.role, u.email, u.display_name
                FROM {SCHEMA}.vachaspati_admin_sessions s
                JOIN {SCHEMA}.vachaspati_admin_roles ar ON ar.user_id = s.user_id AND ar.active = true
                JOIN {SCHEMA}.vachaspati_admin_mfa m ON m.user_id = s.user_id AND m.confirmed_at IS NOT NULL
                JOIN {SCHEMA}.vachaspati_users u ON u.id = s.user_id AND u.disabled_at IS NULL
                WHERE s.token_hash = :th
                  AND s.revoked_at IS NULL
                  AND s.expires_at > now()
                LIMIT 1
                """
            ),
            {"th": sha256_hex(token)},
        )
    ).mappings().first()
    return AdminContext(**dict(row)) if row else None


async def require_admin_roles(
    request: Request, db: AsyncSession, roles: Iterable[str]
) -> AdminContext:
    admin = await get_admin_from_session(request, db)
    if not admin or admin.role not in set(roles):
        raise ForbiddenError("Forbidden")
    return admin


async def get_eligible_enrollment(request: Request, db: AsyncSession) -> AdminContext | None:
    user = await get_current_user(request, db)
    if not user:
        return None
    row = (
        await db.execute(
            text(
                f"""
                SELECT role FROM {SCHEMA}.vachaspati_admin_roles
                WHERE user_id = :uid AND active = true LIMIT 1
                """
            ),
            {"uid": user["id"]},
        )
    ).first()
    if not row:
        return None
    return AdminContext(
        user_id=user["id"],
        role=row[0],
        email=user["email"],
        display_name=user["display_name"],
    )
