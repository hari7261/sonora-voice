"""Baseline representing the 35 existing Supabase tables across 8 SQL migrations.

For existing Supabase staging/production databases, run:
    alembic stamp 0001_baseline

For fresh local/CI PostgreSQL databases, apply supabase/migrations/*.sql in order
(e.g. via scripts/bootstrap_db.py) before running alembic upgrade head.

Revision ID: 0001_baseline
Revises:
Create Date: 2026-12-29
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0001_baseline"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Intentionally non-destructive baseline stamp.
    # Verifies the vachaspati_private schema exists.
    op.execute("CREATE SCHEMA IF NOT EXISTS vachaspati_private")


def downgrade() -> None:
    # Never drop baseline customer tables in downgrade.
    pass
