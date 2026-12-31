"""Pytest fixtures wired to real isolated PostgreSQL 16 and Redis 7."""

from __future__ import annotations

import os
import secrets
from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

# Set test environment BEFORE importing app modules
os.environ.setdefault("ENV", "test")
os.environ.setdefault("APP_ORIGIN", "http://localhost:3000")
os.environ.setdefault(
    "DATABASE_URL", "postgresql://vachaspati:test_pass_local@127.0.0.1:5432/vachaspati_test"
)
os.environ.setdefault("DATABASE_SSL_MODE", "disable")
os.environ.setdefault("REDIS_URL", "redis://127.0.0.1:6379/0")
os.environ.setdefault("ADMIN_MFA_ENCRYPTION_KEY", secrets.token_hex(32))
os.environ.setdefault("INTERNAL_SERVICE_TOKEN", secrets.token_urlsafe(32))
os.environ.setdefault("RAZORPAY_KEY_ID", "rzp_test_local_key")
os.environ.setdefault("RAZORPAY_KEY_SECRET", secrets.token_urlsafe(24))
os.environ.setdefault("RAZORPAY_WEBHOOK_SECRET", secrets.token_urlsafe(24))
os.environ.setdefault("OPENROUTER_API_KEY", "sk-or-test-key-placeholder")
os.environ.setdefault("SHERPA_INFERENCE_URL", "http://127.0.0.1:18080")
os.environ.setdefault("SHERPA_WORKER_SECRET", secrets.token_urlsafe(32))
os.environ.setdefault("LIVEKIT_URL", "ws://127.0.0.1:7880")
os.environ.setdefault("LIVEKIT_API_KEY", "test-livekit")
os.environ.setdefault("LIVEKIT_API_SECRET", secrets.token_urlsafe(32))

import contextlib

from app.core.config import get_settings  # noqa: E402
from app.core.redis import close_redis  # noqa: E402
from app.database.session import SCHEMA, db_session, dispose_engine  # noqa: E402
from app.main import app  # noqa: E402

ORIGIN_HEADERS = {"Origin": "http://localhost:3000"}


@pytest_asyncio.fixture(autouse=True)
async def reset_async_pools() -> AsyncIterator[None]:
    get_settings.cache_clear()
    await close_redis()
    await dispose_engine()
    yield
    await close_redis()
    await dispose_engine()


@pytest_asyncio.fixture
async def client() -> AsyncIterator[AsyncClient]:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://localhost:3000") as ac:
        yield ac


@pytest.fixture
def origin_headers() -> dict[str, str]:
    return dict(ORIGIN_HEADERS)


@pytest_asyncio.fixture
async def clean_tables() -> None:
    """Truncate mutable test data tables while preserving seeded plans, rates, and settings."""
    async with db_session() as db:
        await db.execute(
            text(
                f"""
                TRUNCATE TABLE
                  {SCHEMA}.vachaspati_tool_executions,
                  {SCHEMA}.vachaspati_agent_tools,
                  {SCHEMA}.vachaspati_agent_knowledge,
                  {SCHEMA}.vachaspati_knowledge_chunks,
                  {SCHEMA}.vachaspati_knowledge_sources,
                  {SCHEMA}.vachaspati_voice_sessions,
                  {SCHEMA}.vachaspati_credit_reservations,
                  {SCHEMA}.vachaspati_notification_reads,
                  {SCHEMA}.vachaspati_support_messages,
                  {SCHEMA}.vachaspati_support_tickets,
                  {SCHEMA}.vachaspati_announcements,
                  {SCHEMA}.vachaspati_service_incidents,
                  {SCHEMA}.vachaspati_payment_events,
                  {SCHEMA}.vachaspati_payment_orders,
                  {SCHEMA}.vachaspati_credit_packages,
                  {SCHEMA}.vachaspati_admin_audit,
                  {SCHEMA}.vachaspati_admin_sessions,
                  {SCHEMA}.vachaspati_admin_mfa,
                  {SCHEMA}.vachaspati_admin_roles,
                  {SCHEMA}.vachaspati_api_usage,
                  {SCHEMA}.vachaspati_credit_ledger,
                  {SCHEMA}.vachaspati_concurrency_slots,
                  {SCHEMA}.vachaspati_request_limits,
                  {SCHEMA}.vachaspati_messages,
                  {SCHEMA}.vachaspati_conversations,
                  {SCHEMA}.vachaspati_api_keys,
                  {SCHEMA}.vachaspati_agent_domains,
                  {SCHEMA}.vachaspati_agents,
                  {SCHEMA}.vachaspati_account_members,
                  {SCHEMA}.vachaspati_accounts,
                  {SCHEMA}.vachaspati_email_verifications,
                  {SCHEMA}.vachaspati_password_resets,
                  {SCHEMA}.vachaspati_login_attempts,
                  {SCHEMA}.vachaspati_sessions,
                  {SCHEMA}.vachaspati_users
                CASCADE
                """
            )
        )
        await db.execute(
            text(
                f"""
                INSERT INTO {SCHEMA}.vachaspati_platform_settings (key, value, description)
                VALUES
                  ('signup_enabled', 'true'::jsonb, 'Allow new registrations'),
                  ('agent_publishing_enabled', 'true'::jsonb, 'Allow customers to publish new agents'),
                  ('maintenance_mode', 'false'::jsonb, 'Temporarily disable public AI execution'),
                  ('email_verification_required', 'false'::jsonb, 'Require confirmed email before account access'),
                  ('openrouter_free_fallbacks_enabled', 'true'::jsonb, 'Allow catalog-verified free OpenRouter fallback routing')
                ON CONFLICT (key) DO NOTHING
                """
            )
        )
        await db.commit()
    # Clear Redis rate-limit keys between tests
    from app.core.redis import get_redis

    rd = await get_redis()
    if rd is not None:
        with contextlib.suppress(Exception):
            await rd.flushdb()
