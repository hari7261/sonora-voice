"""Alembic async migration environment targeting vachaspati_private schema."""

from __future__ import annotations

import asyncio
import os
from logging.config import fileConfig

from alembic import context
from sqlalchemy import pool, text
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.config import get_settings

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

VERSION_SCHEMA = "vachaspati_private"
target_metadata = None


def _get_url() -> str:
    env_url = os.getenv("DATABASE_URL")
    if env_url:
        if env_url.startswith("postgres://"):
            return "postgresql+asyncpg://" + env_url[len("postgres://") :]
        if env_url.startswith("postgresql://"):
            return "postgresql+asyncpg://" + env_url[len("postgresql://") :]
        return env_url
    return get_settings().async_database_url


def run_migrations_offline() -> None:
    url = _get_url() or "postgresql+asyncpg://localhost/postgres"
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        version_table_schema=VERSION_SCHEMA,
        include_schemas=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    connection.execute(text(f"CREATE SCHEMA IF NOT EXISTS {VERSION_SCHEMA}"))
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        version_table_schema=VERSION_SCHEMA,
        include_schemas=True,
    )
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    url = _get_url()
    if not url:
        raise RuntimeError("DATABASE_URL must be set to run Alembic migrations")
    connect_args = {"statement_cache_size": 0}
    if os.getenv("DATABASE_SSL_MODE") == "disable":
        connect_args["ssl"] = False  # type: ignore[assignment]
    connectable = create_async_engine(url, poolclass=pool.NullPool, connect_args=connect_args)
    async with connectable.begin() as connection:
        await connection.run_sync(do_run_migrations)
    await connectable.dispose()


def run_migrations_online() -> None:
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
