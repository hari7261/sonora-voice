"""Async SQLAlchemy 2.0 database engine configured for Supabase/PgBouncer transaction pooling."""

from __future__ import annotations

import ssl
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import get_settings

SCHEMA = "vachaspati_private"

_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None


def _build_connect_args() -> dict[str, object]:
    settings = get_settings()
    args: dict[str, object] = {
        "statement_cache_size": settings.database_statement_cache_size,
        "command_timeout": 30,
    }
    if settings.database_ssl_mode == "disable":
        args["ssl"] = False
    elif settings.database_ssl_mode in ("require", "verify-full"):
        ctx = ssl.create_default_context()
        if settings.database_ssl_mode == "require" and not settings.is_production:
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
        args["ssl"] = ctx
    return args


def get_engine() -> AsyncEngine:
    global _engine, _session_factory
    settings = get_settings()
    url = settings.async_database_url
    if not url:
        raise RuntimeError("DATABASE_URL is required for Vachaspati control plane")
    if _engine is None:
        _engine = create_async_engine(
            url,
            pool_size=settings.database_pool_size,
            max_overflow=settings.database_max_overflow,
            pool_timeout=settings.database_pool_timeout,
            pool_pre_ping=True,
            pool_recycle=1800,
            connect_args=_build_connect_args(),
        )
        _session_factory = async_sessionmaker(
            bind=_engine,
            class_=AsyncSession,
            expire_on_commit=False,
            autoflush=False,
        )
    return _engine


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    if _session_factory is None:
        get_engine()
    assert _session_factory is not None
    return _session_factory


async def get_db() -> AsyncIterator[AsyncSession]:
    """FastAPI dependency yielding an async database session."""
    factory = get_session_factory()
    async with factory() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise


@asynccontextmanager
async def db_session() -> AsyncIterator[AsyncSession]:
    factory = get_session_factory()
    async with factory() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise


async def dispose_engine() -> None:
    global _engine, _session_factory
    if _engine is not None:
        await _engine.dispose()
        _engine = None
        _session_factory = None


async def db_ping() -> bool:
    try:
        async with db_session() as session:
            await session.execute(text("SELECT 1"))
            return True
    except Exception:
        return False
