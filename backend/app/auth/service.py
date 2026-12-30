"""Shared authentication, session, origin validation, rate limiting, and platform flag services."""

from __future__ import annotations

from urllib.parse import urlparse

import httpx
from fastapi import Request, Response
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.exceptions import ServiceUnavailableError
from app.core.redis import redis_sliding_window_allow
from app.core.security import TOKEN_43_RE, generate_token, sha256_hex
from app.database.session import SCHEMA


def client_ip(request: Request) -> str:
    settings = get_settings()
    if settings.trust_proxy_headers:
        for hdr in ("x-vercel-forwarded-for", "cf-connecting-ip", "x-real-ip", "x-forwarded-for"):
            val = request.headers.get(hdr)
            if val:
                return val.split(",")[0].strip()[:80]
    return (request.client.host if request.client else "unknown")[:80]


def safe_origin(request: Request) -> bool:
    """Validate Origin header for cookie-authenticated state-changing requests (CSRF defense)."""
    origin = request.headers.get("origin")
    if not origin:
        return False
    settings = get_settings()
    try:
        supplied = urlparse(origin)
    except ValueError:
        return False
    if not supplied.scheme or not supplied.netloc:
        return False
    host = (supplied.hostname or "").lower()
    loopback = host in ("localhost", "127.0.0.1", "::1")
    proto_ok = supplied.scheme == "https" or (
        supplied.scheme == "http" and (not settings.is_production or loopback)
    )
    if not proto_ok:
        return False
    supplied_origin = f"{supplied.scheme}://{supplied.netloc}".lower()
    allowed = {o.lower() for o in settings.cors_allow_origins}
    if supplied_origin in allowed:
        return True
    # Allow exact match with request's own Host (or forwarded host only when proxy is trusted)
    own_host = request.headers.get("host", "").split(",")[0].strip().lower()
    if own_host and supplied.netloc.lower() == own_host:
        return True
    if settings.trust_proxy_headers:
        fwd_host = request.headers.get("x-forwarded-host", "").split(",")[0].strip().lower()
        if fwd_host and supplied.netloc.lower() == fwd_host:
            return True
    return False


def set_session_cookie(response: Response, token: str, *, admin: bool = False) -> None:
    settings = get_settings()
    name = settings.admin_cookie_name if admin else settings.session_cookie_name
    max_age = (
        settings.admin_session_ttl_hours * 3600
        if admin
        else settings.session_ttl_days * 86400
    )
    response.set_cookie(
        key=name,
        value=token,
        max_age=max_age,
        path="/",
        httponly=True,
        secure=settings.cookie_secure,
        samesite="strict",
    )


def clear_session_cookie(response: Response, *, admin: bool = False) -> None:
    settings = get_settings()
    name = settings.admin_cookie_name if admin else settings.session_cookie_name
    response.delete_cookie(
        key=name,
        path="/",
        httponly=True,
        secure=settings.cookie_secure,
        samesite="strict",
    )


async def get_platform_flag(db: AsyncSession, key: str, default: bool = False) -> bool:
    row = (
        await db.execute(
            text(f"SELECT value FROM {SCHEMA}.vachaspati_platform_settings WHERE key = :k LIMIT 1"),
            {"k": key},
        )
    ).first()
    if row is None:
        return default
    return row[0] if isinstance(row[0], bool) else default


async def create_user_session(db: AsyncSession, user_id: str) -> str:
    token = generate_token(32)
    days = get_settings().session_ttl_days
    await db.execute(
        text(
            f"""
            INSERT INTO {SCHEMA}.vachaspati_sessions (user_id, token_hash, expires_at)
            VALUES (:uid, :th, now() + make_interval(days => :days))
            """
        ),
        {"uid": user_id, "th": sha256_hex(token), "days": days},
    )
    return token


async def get_session_user(db: AsyncSession, token: str | None) -> dict[str, str] | None:
    if not token or not TOKEN_43_RE.match(token):
        return None
    row = (
        await db.execute(
            text(
                f"""
                SELECT u.id::text, u.email, u.display_name
                FROM {SCHEMA}.vachaspati_sessions s
                JOIN {SCHEMA}.vachaspati_users u ON u.id = s.user_id
                WHERE s.token_hash = :th
                  AND s.revoked_at IS NULL
                  AND s.expires_at > now()
                  AND u.disabled_at IS NULL
                  AND (
                    u.email_verified_at IS NOT NULL
                    OR COALESCE(
                      (SELECT p.value FROM {SCHEMA}.vachaspati_platform_settings p WHERE p.key = 'email_verification_required'),
                      'false'::jsonb
                    ) = 'false'::jsonb
                  )
                LIMIT 1
                """
            ),
            {"th": sha256_hex(token)},
        )
    ).mappings().first()
    return dict(row) if row else None


async def revoke_user_session(db: AsyncSession, token: str | None) -> None:
    if not token or not TOKEN_43_RE.match(token):
        return
    await db.execute(
        text(
            f"""
            UPDATE {SCHEMA}.vachaspati_sessions
            SET revoked_at = now()
            WHERE token_hash = :th AND revoked_at IS NULL
            """
        ),
        {"th": sha256_hex(token)},
    )


async def is_rate_limited(db: AsyncSession, identifier: str, limit: int = 8, window_minutes: int = 15) -> bool:
    hashed = sha256_hex(identifier)
    # Try Redis fast path first; fall back to PostgreSQL authoritatively.
    redis_allowed = await redis_sliding_window_allow(
        f"rl:{hashed}", limit=limit, window_seconds=window_minutes * 60
    )
    if redis_allowed is not None:
        return not redis_allowed
    count = (
        await db.execute(
            text(
                f"""
                SELECT count(*)::int
                FROM {SCHEMA}.vachaspati_login_attempts
                WHERE identifier_hash = :h
                  AND attempted_at > now() - make_interval(mins => :mins)
                """
            ),
            {"h": hashed, "mins": window_minutes},
        )
    ).scalar_one()
    return int(count) >= limit


async def record_attempt(db: AsyncSession, identifier: str) -> None:
    await db.execute(
        text(f"INSERT INTO {SCHEMA}.vachaspati_login_attempts (identifier_hash) VALUES (:h)"),
        {"h": sha256_hex(identifier)},
    )


async def send_resend_email(to_email: str, subject: str, html_body: str) -> None:
    settings = get_settings()
    if not settings.email_configured:
        raise ServiceUnavailableError("Email provider is not configured")
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.post(
            "https://api.resend.com/emails",
            headers={
                "Authorization": f"Bearer {settings.resend_api_key}",
                "Content-Type": "application/json",
            },
            json={
                "from": settings.mail_from,
                "to": [to_email],
                "subject": subject,
                "html": html_body,
            },
        )
    if resp.status_code >= 400:
        raise ServiceUnavailableError(f"Email provider returned HTTP {resp.status_code}")


async def send_verification_email(db: AsyncSession, email: str, user_id: str) -> None:
    settings = get_settings()
    if not settings.email_configured:
        raise ServiceUnavailableError("EMAIL_NOT_CONFIGURED")
    origin = urlparse(settings.app_origin)
    if origin.scheme != "https" and settings.is_production:
        raise ServiceUnavailableError("EMAIL_ORIGIN_NOT_HTTPS")
    token = generate_token(32)
    await db.execute(
        text(
            f"""
            INSERT INTO {SCHEMA}.vachaspati_email_verifications (user_id, token_hash, expires_at)
            VALUES (:uid, :th, now() + interval '24 hours')
            """
        ),
        {"uid": user_id, "th": sha256_hex(token)},
    )
    verify_url = f"{settings.app_origin.rstrip('/')}/verify-email?token={token}"
    await send_resend_email(
        email,
        "Verify your Vāchaspati AI email address",
        (
            "<p>Verify your email to access your Vāchaspati AI workspace.</p>"
            f'<p><a href="{verify_url}">Verify email</a></p>'
            "<p>This link expires in 24 hours.</p>"
        ),
    )


async def send_password_reset_email(email: str, token: str) -> None:
    settings = get_settings()
    if not settings.email_configured:
        raise ServiceUnavailableError("EMAIL_NOT_CONFIGURED")
    origin = urlparse(settings.app_origin)
    if origin.scheme != "https" and settings.is_production:
        raise ServiceUnavailableError("EMAIL_ORIGIN_NOT_HTTPS")
    reset_url = f"{settings.app_origin.rstrip('/')}/reset-password?token={token}"
    await send_resend_email(
        email,
        "Reset your Vāchaspati AI password",
        (
            "<p>A password reset was requested for your Vāchaspati AI account.</p>"
            f'<p><a href="{reset_url}">Reset your password</a></p>'
            "<p>This link expires in 30 minutes. If you did not request it, ignore this email.</p>"
        ),
    )
