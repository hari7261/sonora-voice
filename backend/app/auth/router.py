"""Customer authentication routes: register, login, logout, me, password reset, email verification."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import require_safe_origin
from app.auth.service import (
    clear_session_cookie,
    client_ip,
    create_user_session,
    get_platform_flag,
    get_session_user,
    is_rate_limited,
    record_attempt,
    revoke_user_session,
    send_password_reset_email,
    send_verification_email,
    set_session_cookie,
)
from app.core.config import get_settings
from app.core.exceptions import AppError, AuthError, ConflictError, ForbiddenError, ServiceUnavailableError
from app.core.security import (
    TOKEN_43_RE,
    generate_token,
    hash_password,
    normalize_email,
    password_acceptable,
    sha256_hex,
    verify_password,
)
from app.database.session import SCHEMA, get_db

router = APIRouter(prefix="/api/auth", tags=["auth"])


class AuthCredentials(BaseModel):
    email: str = ""
    password: str = ""
    displayName: str = ""


class EmailRequest(BaseModel):
    email: str = ""


class TokenPasswordRequest(BaseModel):
    token: str = ""
    password: str = ""


class TokenRequest(BaseModel):
    token: str = ""


@router.get("/me")
async def me(request: Request, db: AsyncSession = Depends(get_db)) -> JSONResponse:
    token = request.cookies.get(get_settings().session_cookie_name)
    user = await get_session_user(db, token)
    return JSONResponse(
        {"authenticated": user is not None, "user": user},
        headers={"Cache-Control": "no-store"},
    )


@router.post("/register", dependencies=[Depends(require_safe_origin)])
async def register(
    payload: AuthCredentials, request: Request, db: AsyncSession = Depends(get_db)
) -> JSONResponse:
    email = normalize_email(payload.email)
    if not email or not password_acceptable(payload.password):
        raise AppError("Provide a valid email and a password of 12–128 characters.", 400)
    display_name = payload.displayName.strip()
    if not display_name or len(display_name) > 120:
        raise AppError("Name must be between 1 and 120 characters.", 400)

    if not await get_platform_flag(db, "signup_enabled", True):
        raise ForbiddenError("New registrations are temporarily disabled.")
    verification_required = await get_platform_flag(db, "email_verification_required", False)
    if verification_required and not get_settings().email_configured:
        raise ServiceUnavailableError("Email verification is not configured by the platform")

    rate_key = f"register:{email}:{client_ip(request)}"
    if await is_rate_limited(db, rate_key, limit=8, window_minutes=15):
        raise AppError("Registration limit exceeded. Try again later.", 429)
    await record_attempt(db, rate_key)

    pw_hash = await asyncio.to_thread(hash_password, payload.password)
    try:
        user_id = (
            await db.execute(
                text(
                    f"""
                    INSERT INTO {SCHEMA}.vachaspati_users (email, password_hash, display_name)
                    VALUES (:email, :ph, :dn)
                    RETURNING id::text
                    """
                ),
                {"email": email, "ph": pw_hash, "dn": display_name},
            )
        ).scalar_one()

        account_id = (
            await db.execute(
                text(
                    f"""
                    INSERT INTO {SCHEMA}.vachaspati_accounts (owner_id, name, plan_id)
                    VALUES (
                      :uid,
                      :name,
                      (SELECT id FROM {SCHEMA}.vachaspati_plans WHERE enabled = true ORDER BY monthly_credits ASC LIMIT 1)
                    )
                    RETURNING id::text
                    """
                ),
                {"uid": user_id, "name": f"{display_name} workspace"},
            )
        ).scalar_one()

        await db.execute(
            text(
                f"""
                INSERT INTO {SCHEMA}.vachaspati_account_members (account_id, user_id, role)
                VALUES (:aid, :uid, 'owner')
                """
            ),
            {"aid": account_id, "uid": user_id},
        )
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        if "23505" in str(exc) or "unique" in str(exc).lower():
            raise ConflictError("An account with this email already exists.") from exc
        raise

    if verification_required:
        delivered = True
        try:
            await send_verification_email(db, email, user_id)
            await db.commit()
        except Exception:
            await db.rollback()
            delivered = False
        return JSONResponse(
            {
                "ok": True,
                "verification_required": True,
                "verification_email_sent": delivered,
            },
            status_code=201,
            headers={"Cache-Control": "no-store"},
        )

    token = await create_user_session(db, user_id)
    await db.commit()
    response = JSONResponse(
        {"ok": True, "user": {"id": user_id, "email": email, "display_name": display_name}},
        status_code=201,
        headers={"Cache-Control": "no-store"},
    )
    set_session_cookie(response, token, admin=False)
    return response


@router.post("/login", dependencies=[Depends(require_safe_origin)])
async def login(
    payload: AuthCredentials, request: Request, db: AsyncSession = Depends(get_db)
) -> JSONResponse:
    email = normalize_email(payload.email)
    if not email or not password_acceptable(payload.password):
        raise AppError("Provide a valid email and a password of 12–128 characters.", 400)

    ip = client_ip(request)
    rate_key = f"login:{email}:{ip}"
    if await is_rate_limited(db, rate_key, limit=8, window_minutes=15):
        raise AppError("Too many attempts. Please try again later.", 429)

    user = (
        await db.execute(
            text(
                f"""
                SELECT id::text, email, display_name, password_hash, disabled_at, email_verified_at
                FROM {SCHEMA}.vachaspati_users
                WHERE email = :email
                LIMIT 1
                """
            ),
            {"email": email},
        )
    ).mappings().first()

    if user:
        matches = await asyncio.to_thread(verify_password, payload.password, user["password_hash"])
    else:
        # Constant-work scrypt execution to limit account enumeration timing side channels.
        await asyncio.to_thread(hash_password, payload.password)
        matches = False

    if not user or not matches or user["disabled_at"] is not None:
        await record_attempt(db, rate_key)
        await db.commit()
        raise AuthError("Invalid email or password.", status_code=401)

    if await get_platform_flag(db, "email_verification_required", False) and user["email_verified_at"] is None:
        return JSONResponse(
            {"error": "Please verify your email before signing in.", "verification_required": True},
            status_code=403,
            headers={"Cache-Control": "no-store"},
        )

    token = await create_user_session(db, user["id"])
    await db.commit()
    response = JSONResponse(
        {
            "ok": True,
            "user": {"id": user["id"], "email": user["email"], "display_name": user["display_name"]},
        },
        headers={"Cache-Control": "no-store"},
    )
    set_session_cookie(response, token, admin=False)
    return response


@router.post("/logout", dependencies=[Depends(require_safe_origin)])
async def logout(request: Request, db: AsyncSession = Depends(get_db)) -> Response:
    token = request.cookies.get(get_settings().session_cookie_name)
    await revoke_user_session(db, token)
    await db.commit()
    response = JSONResponse({"ok": True}, headers={"Cache-Control": "no-store"})
    clear_session_cookie(response, admin=False)
    return response


@router.post("/password-reset/request", dependencies=[Depends(require_safe_origin)])
async def password_reset_request(
    payload: EmailRequest, request: Request, db: AsyncSession = Depends(get_db)
) -> JSONResponse:
    email = normalize_email(payload.email)
    if not email:
        raise AppError("Valid email required", 400)
    if not get_settings().email_configured:
        raise ServiceUnavailableError("Password recovery is not configured")

    # SEC-03 fix: composite IP + email rate limit key
    rate_key = f"reset:{email}:{client_ip(request)}"
    if await is_rate_limited(db, rate_key, limit=8, window_minutes=15):
        raise AppError("Please try again later", 429)
    await record_attempt(db, rate_key)

    user = (
        await db.execute(
            text(
                f"""
                SELECT id::text FROM {SCHEMA}.vachaspati_users
                WHERE email = :email AND disabled_at IS NULL LIMIT 1
                """
            ),
            {"email": email},
        )
    ).first()
    if user:
        token = generate_token(32)
        await db.execute(
            text(
                f"""
                INSERT INTO {SCHEMA}.vachaspati_password_resets (user_id, token_hash, expires_at)
                VALUES (:uid, :th, now() + interval '30 minutes')
                """
            ),
            {"uid": user[0], "th": sha256_hex(token)},
        )
        await db.commit()
        try:
            await send_password_reset_email(email, token)
        except Exception:
            raise ServiceUnavailableError("Password recovery email service unavailable") from None
    else:
        await db.commit()

    return JSONResponse(
        {"ok": True, "message": "If an account exists, a reset email has been sent."},
        headers={"Cache-Control": "no-store"},
    )


@router.post("/password-reset/confirm", dependencies=[Depends(require_safe_origin)])
async def password_reset_confirm(
    payload: TokenPasswordRequest, db: AsyncSession = Depends(get_db)
) -> JSONResponse:
    if not TOKEN_43_RE.match(payload.token) or not password_acceptable(payload.password):
        raise AppError("Invalid token or password must be 12–128 characters", 400)
    pw_hash = await asyncio.to_thread(hash_password, payload.password)
    token_hash = sha256_hex(payload.token)

    row = (
        await db.execute(
            text(
                f"""
                SELECT id::text, user_id::text
                FROM {SCHEMA}.vachaspati_password_resets
                WHERE token_hash = :th AND used_at IS NULL AND expires_at > now()
                FOR UPDATE
                """
            ),
            {"th": token_hash},
        )
    ).mappings().first()
    if not row:
        raise AppError("Reset link is invalid or expired", 400)

    await db.execute(
        text(
            f"""
            UPDATE {SCHEMA}.vachaspati_users
            SET password_hash = :ph, updated_at = now()
            WHERE id = :uid
            """
        ),
        {"ph": pw_hash, "uid": row["user_id"]},
    )
    await db.execute(
        text(f"UPDATE {SCHEMA}.vachaspati_password_resets SET used_at = now() WHERE id = :id"),
        {"id": row["id"]},
    )
    # Invalidate ALL active user & admin sessions after password reset
    await db.execute(
        text(
            f"UPDATE {SCHEMA}.vachaspati_sessions SET revoked_at = now() WHERE user_id = :uid AND revoked_at IS NULL"
        ),
        {"uid": row["user_id"]},
    )
    await db.execute(
        text(
            f"UPDATE {SCHEMA}.vachaspati_admin_sessions SET revoked_at = now() WHERE user_id = :uid AND revoked_at IS NULL"
        ),
        {"uid": row["user_id"]},
    )
    await db.commit()
    return JSONResponse({"ok": True}, headers={"Cache-Control": "no-store"})


@router.post("/verify/request", dependencies=[Depends(require_safe_origin)])
async def verify_email_request(
    payload: AuthCredentials, request: Request, db: AsyncSession = Depends(get_db)
) -> JSONResponse:
    email = normalize_email(payload.email)
    if not email or not payload.password:
        raise AppError("Email and password are required", 400)
    if not get_settings().email_configured:
        raise ServiceUnavailableError("Email verification provider is unavailable")

    rate_key = f"email-verify:{email}:{client_ip(request)}"
    if await is_rate_limited(db, rate_key, limit=8, window_minutes=15):
        raise AppError("Too many email requests", 429)
    await record_attempt(db, rate_key)

    row = (
        await db.execute(
            text(
                f"""
                SELECT id::text, password_hash, email_verified_at
                FROM {SCHEMA}.vachaspati_users
                WHERE email = :email AND disabled_at IS NULL
                LIMIT 1
                """
            ),
            {"email": email},
        )
    ).mappings().first()
    if (
        row
        and row["email_verified_at"] is None
        and await asyncio.to_thread(verify_password, payload.password, row["password_hash"])
    ):
        await send_verification_email(db, email, row["id"])
    await db.commit()
    return JSONResponse(
        {"ok": True, "message": "If the account is eligible, a verification email has been sent."},
        headers={"Cache-Control": "no-store"},
    )


@router.post("/verify/confirm", dependencies=[Depends(require_safe_origin)])
async def verify_email_confirm(payload: TokenRequest, db: AsyncSession = Depends(get_db)) -> JSONResponse:
    if not TOKEN_43_RE.match(payload.token):
        raise AppError("Invalid verification token", 400)
    row = (
        await db.execute(
            text(
                f"""
                SELECT id::text, user_id::text
                FROM {SCHEMA}.vachaspati_email_verifications
                WHERE token_hash = :th AND used_at IS NULL AND expires_at > now()
                FOR UPDATE
                """
            ),
            {"th": sha256_hex(payload.token)},
        )
    ).mappings().first()
    if not row:
        raise AppError("Verification token is invalid or expired", 400)
    await db.execute(
        text(
            f"""
            UPDATE {SCHEMA}.vachaspati_users
            SET email_verified_at = COALESCE(email_verified_at, now()), updated_at = now()
            WHERE id = :uid
            """
        ),
        {"uid": row["user_id"]},
    )
    await db.execute(
        text(
            f"""
            UPDATE {SCHEMA}.vachaspati_email_verifications
            SET used_at = now() WHERE user_id = :uid AND used_at IS NULL
            """
        ),
        {"uid": row["user_id"]},
    )
    await db.commit()
    return JSONResponse({"ok": True}, headers={"Cache-Control": "no-store"})
