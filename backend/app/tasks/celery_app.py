"""Celery background tasks for reservation reconciliation, catalog sync, retention cleanup, and email."""

from __future__ import annotations

import asyncio
from datetime import timedelta

from celery import Celery
from sqlalchemy import text

from app.core.config import get_settings
from app.core.logging import get_logger
from app.credits.service import reconcile_expired_reservations
from app.database.session import SCHEMA, db_session
from app.providers.openrouter import sync_free_fallback_registry

logger = get_logger(__name__)
settings = get_settings()

broker = settings.celery_broker_url or settings.redis_url or "redis://redis:6379/0"
backend = settings.celery_result_backend or settings.redis_url or "redis://redis:6379/1"

celery_app = Celery("vachaspati", broker=broker, backend=backend)
celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    enable_utc=True,
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    beat_schedule={
        "reconcile-expired-reservations": {
            "task": "vachaspati.reconcile_reservations",
            "schedule": timedelta(minutes=2),
        },
        "cleanup-ephemeral-limits": {
            "task": "vachaspati.cleanup_rate_limits",
            "schedule": timedelta(minutes=15),
        },
        "sync-openrouter-free-catalog": {
            "task": "vachaspati.sync_openrouter_catalog",
            "schedule": timedelta(hours=1),
        },
    },
)


def _run_async(coro):
    return asyncio.run(coro)


@celery_app.task(name="vachaspati.reconcile_reservations", bind=True, max_retries=3)
def reconcile_reservations_task(self) -> dict[str, int]:
    async def _run() -> int:
        async with db_session() as db:
            return await reconcile_expired_reservations(db)

    try:
        count = _run_async(_run())
        logger.info("reservations_reconciled", count=count)
        return {"reconciled": count}
    except Exception as exc:
        raise self.retry(exc=exc, countdown=30) from exc


@celery_app.task(name="vachaspati.cleanup_rate_limits")
def cleanup_rate_limits_task() -> dict[str, int]:
    async def _run() -> int:
        async with db_session() as db:
            r1 = await db.execute(
                text(f"DELETE FROM {SCHEMA}.vachaspati_login_attempts WHERE attempted_at < now() - interval '24 hours'")
            )
            r2 = await db.execute(
                text(f"DELETE FROM {SCHEMA}.vachaspati_request_limits WHERE attempted_at < now() - interval '2 hours'")
            )
            await db.commit()
            return int((r1.rowcount or 0) + (r2.rowcount or 0))

    deleted = _run_async(_run())
    return {"deleted": deleted}


@celery_app.task(name="vachaspati.sync_openrouter_catalog", bind=True, max_retries=2)
def sync_openrouter_catalog_task(self) -> dict[str, int]:
    async def _run() -> dict[str, int]:
        async with db_session() as db:
            return await sync_free_fallback_registry(db)

    try:
        return _run_async(_run())
    except Exception as exc:
        logger.warning("catalog_sync_failed", error=str(exc))
        raise self.retry(exc=exc, countdown=120) from exc
