"""Separate MFA-protected Super Admin authentication router (fixes SEC-02 lockout DoS)."""

from __future__ import annotations

import asyncio
import json
import re
from typing import Any

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_admin_from_session, get_eligible_enrollment, require_safe_origin
from app.auth.service import (
    clear_session_cookie,
    client_ip,
    is_rate_limited,
    record_attempt,
    set_session_cookie,
)
from app.core.config import get_settings
from app.core.exceptions import AppError, AuthError, ConflictError, ForbiddenError
from app.core.security import (
    decrypt_totp_secret,
    encrypt_totp_secret,
    generate_token,
    hash_password,
    mfa_otpauth_url,
    new_mfa_secret,
    normalize_email,
    sha256_hex,
    verify_password,
    verify_totp,
)
from app.database.session import SCHEMA, get_db

router = APIRouter(prefix="/api/admin/auth", tags=["admin-auth"])


async def write_audit(
    db: AsyncSession,
    actor_id: str,
    action: str,
    target_type: str,
    target_id: str | None = None,
    details: dict[str, Any] | None = None,
) -> None:
    await db.execute(
        text(
            f"""
            INSERT INTO {SCHEMA}.vachaspati_admin_audit (actor_id, action, target_type, target_id, details)
            VALUES (:actor, :action, :ttype, :tid, CAST(:details AS jsonb))
            """
        ),
        {
            "actor": actor_id,
            "action": action,
            "ttype": target_type,
            "tid": target_id,
            "details": json.dumps(details or {}),
        },
    )


async def _start_admin_session(db: AsyncSession, user_id: str) -> str:
    token = generate_token(32)
    hours = get_settings().admin_session_ttl_hours
    await db.execute(
        text(
            f"""
            INSERT INTO {SCHEMA}.vachaspati_admin_sessions (user_id, token_hash, expires_at)
            VALUES (:uid, :th, now() + make_interval(hours => :hrs))
            """
        ),
        {"uid": user_id, "th": sha256_hex(token), "hrs": hours},
    )
    return token


async def _verify_admin_password(db: AsyncSession, email: str, password: str) -> dict[str, Any] | None:
    row = (
        await db.execute(
            text(
                f"""
                SELECT u.id::text, u.email, u.display_name, u.password_hash, u.disabled_at,
                       ar.role, m.secret_encrypted, m.confirmed_at, m.last_counter
                FROM {SCHEMA}.vachaspati_users u
                JOIN {SCHEMA}.vachaspati_admin_roles ar ON ar.user_id = u.id AND ar.active = true
                LEFT JOIN {SCHEMA}.vachaspati_admin_mfa m ON m.user_id = u.id
                WHERE u.email = :email
                LIMIT 1
                """
            ),
            {"email": email},
        )
    ).mappings().first()
    if not row:
        await asyncio.to_thread(hash_password, password)
        return None
    if row["disabled_at"] is not None:
        return None
    ok = await asyncio.to_thread(verify_password, password, row["password_hash"])
    return dict(row) if ok else None


class AdminEnrollBody(BaseModel):
    password: str = ""


class AdminConfirmBody(BaseModel):
    code: str = ""


class AdminLoginBody(BaseModel):
    email: str = ""
    password: str = ""
    code: str = ""


@router.get("/me")
async def admin_me(request: Request, db: AsyncSession = Depends(get_db)) -> JSONResponse:
    admin = await get_admin_from_session(request, db)
    payload = (
        {
            "user_id": admin.user_id,
            "role": admin.role,
            "email": admin.email,
            "display_name": admin.display_name,
        }
        if admin
        else None
    )
    return JSONResponse(
        {"authenticated": admin is not None, "admin": payload},
        headers={"Cache-Control": "no-store"},
    )


@router.post("/logout", dependencies=[Depends(require_safe_origin)])
async def admin_logout(request: Request, db: AsyncSession = Depends(get_db)) -> Response:
    token = request.cookies.get(get_settings().admin_cookie_name)
    if token:
        await db.execute(
            text(
                f"""
                UPDATE {SCHEMA}.vachaspati_admin_sessions
                SET revoked_at = now() WHERE token_hash = :th
                """
            ),
            {"th": sha256_hex(token)},
        )
        await db.commit()
    resp = JSONResponse({"ok": True}, headers={"Cache-Control": "no-store"})
    clear_session_cookie(resp, admin=True)
    return resp


@router.post("/enroll", dependencies=[Depends(require_safe_origin)])
async def admin_enroll(
    body: AdminEnrollBody, request: Request, db: AsyncSession = Depends(get_db)
) -> JSONResponse:
    eligible = await get_eligible_enrollment(request, db)
    if not eligible:
        raise ForbiddenError("Forbidden")
    if not body.password:
        raise AppError("Password confirmation required", 400)
    user = await _verify_admin_password(db, eligible.email, body.password)
    if not user or user["id"] != eligible.user_id:
        raise AuthError("Invalid password", status_code=401)
    prior = (
        await db.execute(
            text(f"SELECT confirmed_at FROM {SCHEMA}.vachaspati_admin_mfa WHERE user_id = :uid"),
            {"uid": eligible.user_id},
        )
    ).first()
    if prior and prior[0] is not None:
        raise ConflictError("MFA is already enrolled")

    secret = new_mfa_secret()
    encrypted = encrypt_totp_secret(secret)
    await db.execute(
        text(
            f"""
            INSERT INTO {SCHEMA}.vachaspati_admin_mfa (user_id, secret_encrypted)
            VALUES (:uid, :enc)
            ON CONFLICT (user_id) DO UPDATE SET
              secret_encrypted = excluded.secret_encrypted,
              created_at = now(),
              last_counter = -1
            WHERE {SCHEMA}.vachaspati_admin_mfa.confirmed_at IS NULL
            """
        ),
        {"uid": eligible.user_id, "enc": encrypted},
    )
    await write_audit(db, eligible.user_id, "mfa.enroll.started", "admin", eligible.user_id)
    await db.commit()
    return JSONResponse(
        {
            "secret": secret,
            "otpauth": mfa_otpauth_url(eligible.email, secret),
            "notice": "Keep this secret private. Add it to an authenticator app and enter its 6-digit code.",
        },
        headers={"Cache-Control": "no-store"},
    )


@router.post("/confirm", dependencies=[Depends(require_safe_origin)])
async def admin_confirm(
    body: AdminConfirmBody, request: Request, db: AsyncSession = Depends(get_db)
) -> JSONResponse:
    eligible = await get_eligible_enrollment(request, db)
    if not eligible:
        raise ForbiddenError("Forbidden")
    row = (
        await db.execute(
            text(
                f"""
                SELECT secret_encrypted, last_counter, confirmed_at
                FROM {SCHEMA}.vachaspati_admin_mfa WHERE user_id = :uid
                """
            ),
            {"uid": eligible.user_id},
        )
    ).mappings().first()
    if not row or row["confirmed_at"] is not None:
        raise ConflictError("MFA enrollment is unavailable")

    counter = verify_totp(decrypt_totp_secret(row["secret_encrypted"]), body.code, int(row["last_counter"]))
    if counter is None:
        raise AuthError("Invalid authenticator code", status_code=401)
    updated = await db.execute(
        text(
            f"""
            UPDATE {SCHEMA}.vachaspati_admin_mfa
            SET confirmed_at = now(), last_counter = :ctr
            WHERE user_id = :uid AND confirmed_at IS NULL AND last_counter < :ctr
            RETURNING user_id
            """
        ),
        {"uid": eligible.user_id, "ctr": counter},
    )
    if updated.first() is None:
        raise ConflictError("Code already used")
    token = await _start_admin_session(db, eligible.user_id)
    await write_audit(db, eligible.user_id, "mfa.enroll.confirmed", "admin", eligible.user_id)
    await db.commit()
    resp = JSONResponse({"ok": True}, headers={"Cache-Control": "no-store"})
    set_session_cookie(resp, token, admin=True)
    return resp


@router.post("/login", dependencies=[Depends(require_safe_origin)])
async def admin_login(
    body: AdminLoginBody, request: Request, db: AsyncSession = Depends(get_db)
) -> JSONResponse:
    email = normalize_email(body.email)
    if not email or not body.password or not re.fullmatch(r"\d{6}", body.code):
        raise AppError("Email, password and 6-digit authenticator code required", 400)

    # SEC-02 FIX: composite IP + email rate limit prevents remote DoS lockout of known admin emails.
    ip = client_ip(request)
    rate_key = f"admin-login:{email}:{ip}"
    if await is_rate_limited(db, rate_key, limit=8, window_minutes=15):
        raise AppError("Too many attempts", 429)

    user = await _verify_admin_password(db, email, body.password)
    if not user or not user["secret_encrypted"] or user["confirmed_at"] is None:
        await record_attempt(db, rate_key)
        await db.commit()
        raise AuthError("Invalid administrator credentials", status_code=401)

    counter = verify_totp(decrypt_totp_secret(user["secret_encrypted"]), body.code, int(user["last_counter"]))
    if counter is None:
        await record_attempt(db, rate_key)
        await db.commit()
        raise AuthError("Invalid administrator credentials", status_code=401)

    updated = await db.execute(
        text(
            f"""
            UPDATE {SCHEMA}.vachaspati_admin_mfa
            SET last_counter = :ctr
            WHERE user_id = :uid AND last_counter < :ctr AND confirmed_at IS NOT NULL
            RETURNING user_id
            """
        ),
        {"uid": user["id"], "ctr": counter},
    )
    if updated.first() is None:
        await record_attempt(db, rate_key)
        await db.commit()
        raise AuthError("Authenticator code already used", status_code=401)

    token = await _start_admin_session(db, user["id"])
    await write_audit(db, user["id"], "admin.login", "admin", user["id"], {"ip": ip})
    await db.commit()
    resp = JSONResponse({"ok": True, "role": user["role"]}, headers={"Cache-Control": "no-store"})
    set_session_cookie(resp, token, admin=True)
    return resp
