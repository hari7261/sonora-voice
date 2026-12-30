"""Bootstrap a fresh local/CI PostgreSQL database with all 8 Supabase SQL migrations.

Refuses to run against non-local hosts unless --allow-remote is passed explicitly.
"""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path
from urllib.parse import urlparse

import asyncpg

ROOT = Path(__file__).resolve().parent.parent
MIGRATIONS_DIR = ROOT / "supabase" / "migrations"


async def main() -> None:
    url = os.environ.get("DATABASE_URL", "")
    if not url:
        raise SystemExit("DATABASE_URL is required")
    url = url.replace("postgresql+asyncpg://", "postgresql://")
    host = (urlparse(url).hostname or "").lower()
    if host not in ("localhost", "127.0.0.1", "::1", "postgres") and "--allow-remote" not in sys.argv:
        raise SystemExit(f"Refusing to bootstrap non-local host '{host}' without --allow-remote")

    sql_files = sorted(MIGRATIONS_DIR.glob("*.sql"))
    if not sql_files:
        raise SystemExit("No SQL migration files found")

    conn = await asyncpg.connect(url)
    try:
        # Local/CI vanilla PostgreSQL lacks Supabase's built-in anon/authenticated roles.
        await conn.execute(
            """
            DO $$
            BEGIN
              IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
                CREATE ROLE anon NOLOGIN;
              END IF;
              IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
                CREATE ROLE authenticated NOLOGIN;
              END IF;
            END $$;
            """
        )
        for path in sql_files:
            print(f"Applying {path.name}...")
            await conn.execute(path.read_text(encoding="utf-8"))
        count = await conn.fetchval(
            "SELECT count(*) FROM pg_tables WHERE schemaname = 'vachaspati_private' AND tablename LIKE 'vachaspati_%'"
        )
        print(f"Bootstrap complete. Tables in vachaspati_private: {count}")
    finally:
        await conn.close()


if __name__ == "__main__":
    asyncio.run(main())
