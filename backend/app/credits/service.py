"""Atomic credit accounting, durable reservation state machine, quotas, concurrency, and reconciliation.

Fixes audited defects:
- BUG-01: Correct column ordering on failed usage insert (credits=0, status_code=status_code).
- BUG-02: Consistent raw-unit billing (seconds for STT, chars for TTS, requests for agent).
- DATA-03: Durable vachaspati_credit_reservations lifecycle with expired reservation reconciliation.
"""

from __future__ import annotations

import math
import uuid
from dataclasses import dataclass
from typing import Literal

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import QuotaError
from app.core.metrics import CREDIT_RESERVATIONS_TOTAL
from app.database.session import SCHEMA

Capability = Literal["agent", "stt", "tts"]


@dataclass(frozen=True)
class Reservation:
    request_id: str
    credits: int
    wallet_charge: int


async def get_credit_balance(db: AsyncSession, account_id: str) -> dict[str, str] | None:
    row = (
        await db.execute(
            text(
                f"""
                SELECT
                  p.monthly_credits::text,
                  p.name AS plan_name,
                  a.wallet_credits::text,
                  GREATEST(
                    0,
                    p.monthly_credits + COALESCE((
                      SELECT sum(l.delta - l.wallet_delta)
                      FROM {SCHEMA}.vachaspati_credit_ledger l
                      WHERE l.account_id = a.id
                        AND l.reason IN ('agent', 'stt', 'tts', 'refund', 'voice_session')
                        AND l.created_at >= date_trunc('month', now())
                    ), 0)
                  )::text AS plan_remaining,
                  COALESCE((
                    SELECT -sum(l.delta)
                    FROM {SCHEMA}.vachaspati_credit_ledger l
                    WHERE l.account_id = a.id
                      AND l.reason IN ('agent', 'stt', 'tts', 'refund', 'voice_session')
                      AND l.created_at >= date_trunc('day', now())
                  ), 0)::text AS used_today,
                  COALESCE((
                    SELECT -sum(l.delta)
                    FROM {SCHEMA}.vachaspati_credit_ledger l
                    WHERE l.account_id = a.id
                      AND l.reason IN ('agent', 'stt', 'tts', 'refund', 'voice_session')
                      AND l.created_at >= date_trunc('week', now())
                  ), 0)::text AS used_week,
                  COALESCE((
                    SELECT -sum(l.delta)
                    FROM {SCHEMA}.vachaspati_credit_ledger l
                    WHERE l.account_id = a.id
                      AND l.reason IN ('agent', 'stt', 'tts', 'refund', 'voice_session')
                      AND l.created_at >= date_trunc('month', now())
                  ), 0)::text AS used_month
                FROM {SCHEMA}.vachaspati_accounts a
                JOIN {SCHEMA}.vachaspati_plans p ON p.id = a.plan_id
                WHERE a.id = :aid
                """
            ),
            {"aid": account_id},
        )
    ).mappings().first()
    if not row:
        return None
    data = dict(row)
    data["remaining"] = str(int(data["plan_remaining"]) + int(data["wallet_credits"]))
    return data


async def reserve_credits(
    db: AsyncSession,
    account_id: str,
    capability: Capability,
    units: int,
    request_id: str | None = None,
    ttl_minutes: int = 5,
) -> Reservation:
    if not isinstance(units, int) or isinstance(units, bool) or units <= 0 or units > 10_000_000:
        raise QuotaError("Invalid billable units", 400)
    req_id = request_id or str(uuid.uuid4())

    # Clear expired concurrency slots for this account before counting.
    await db.execute(
        text(f"DELETE FROM {SCHEMA}.vachaspati_concurrency_slots WHERE account_id = :aid AND expires_at < now()"),
        {"aid": account_id},
    )

    # Lock the account row to serialize concurrent reservations safely.
    acc = (
        await db.execute(
            text(
                f"""
                SELECT
                  p.monthly_credits, p.daily_limit, p.weekly_limit, p.monthly_limit,
                  p.concurrency_limit, a.wallet_credits
                FROM {SCHEMA}.vachaspati_accounts a
                JOIN {SCHEMA}.vachaspati_plans p ON p.id = a.plan_id
                WHERE a.id = :aid AND p.enabled = true
                FOR UPDATE OF a
                """
            ),
            {"aid": account_id},
        )
    ).mappings().first()

    if not acc:
        CREDIT_RESERVATIONS_TOTAL.labels(capability=capability, outcome="no_plan").inc()
        raise QuotaError("No active subscription plan", 403)

    # Idempotency: if reservation already exists for this request_id, return it.
    existing = (
        await db.execute(
            text(
                f"""
                SELECT reserved_credits, wallet_reserved
                FROM {SCHEMA}.vachaspati_credit_reservations
                WHERE request_id = :rid AND account_id = :aid
                """
            ),
            {"rid": req_id, "aid": account_id},
        )
    ).mappings().first()
    if existing:
        return Reservation(
            request_id=req_id,
            credits=int(existing["reserved_credits"]),
            wallet_charge=int(existing["wallet_reserved"]),
        )

    slot_count = int(
        (
            await db.execute(
                text(f"SELECT count(*) FROM {SCHEMA}.vachaspati_concurrency_slots WHERE account_id = :aid"),
                {"aid": account_id},
            )
        ).scalar_one()
    )
    if slot_count >= int(acc["concurrency_limit"]):
        CREDIT_RESERVATIONS_TOTAL.labels(capability=capability, outcome="concurrency_limit").inc()
        raise QuotaError("Concurrent request limit reached", 429)

    rate = (
        await db.execute(
            text(
                f"""
                SELECT unit_size, credits_per_unit
                FROM {SCHEMA}.vachaspati_rates
                WHERE capability = :cap AND enabled = true
                LIMIT 1
                """
            ),
            {"cap": capability},
        )
    ).mappings().first()
    if not rate:
        CREDIT_RESERVATIONS_TOTAL.labels(capability=capability, outcome="unavailable").inc()
        raise QuotaError("Voice capability is unavailable", 503)

    credits = math.ceil(units / int(rate["unit_size"])) * int(rate["credits_per_unit"])
    if credits <= 0:
        raise QuotaError("Invalid credit rate", 503)

    usage = (
        await db.execute(
            text(
                f"""
                SELECT
                  COALESCE(-sum(delta) FILTER (WHERE created_at >= date_trunc('day', now())), 0) AS day_used,
                  COALESCE(-sum(delta) FILTER (WHERE created_at >= date_trunc('week', now())), 0) AS week_used,
                  COALESCE(-sum(delta - wallet_delta) FILTER (WHERE created_at >= date_trunc('month', now())), 0) AS plan_used
                FROM {SCHEMA}.vachaspati_credit_ledger
                WHERE account_id = :aid
                  AND reason IN ('agent', 'stt', 'tts', 'refund', 'voice_session')
                """
            ),
            {"aid": account_id},
        )
    ).mappings().one()

    if credits + int(usage["day_used"]) > int(acc["daily_limit"]):
        CREDIT_RESERVATIONS_TOTAL.labels(capability=capability, outcome="daily_limit").inc()
        raise QuotaError("Daily or weekly credit limit reached", 429)
    if credits + int(usage["week_used"]) > int(acc["weekly_limit"]):
        CREDIT_RESERVATIONS_TOTAL.labels(capability=capability, outcome="weekly_limit").inc()
        raise QuotaError("Daily or weekly credit limit reached", 429)

    plan_cap = min(int(acc["monthly_credits"]), int(acc["monthly_limit"]))
    plan_remaining = max(0, plan_cap - int(usage["plan_used"]))
    wallet_charge = max(0, credits - plan_remaining)
    if wallet_charge > int(acc["wallet_credits"]):
        CREDIT_RESERVATIONS_TOTAL.labels(capability=capability, outcome="insufficient_credits").inc()
        raise QuotaError("Insufficient plan or prepaid credits", 429)

    if wallet_charge > 0:
        updated = await db.execute(
            text(
                f"""
                UPDATE {SCHEMA}.vachaspati_accounts
                SET wallet_credits = wallet_credits - :wc
                WHERE id = :aid AND wallet_credits >= :wc
                """
            ),
            {"aid": account_id, "wc": wallet_charge},
        )
        if updated.rowcount != 1:
            raise QuotaError("Insufficient plan or prepaid credits", 429)

    await db.execute(
        text(
            f"""
            INSERT INTO {SCHEMA}.vachaspati_credit_ledger (account_id, delta, wallet_delta, reason, request_id)
            VALUES (:aid, :delta, :wdelta, :reason, :rid)
            """
        ),
        {
            "aid": account_id,
            "delta": -credits,
            "wdelta": -wallet_charge,
            "reason": capability,
            "rid": req_id,
        },
    )
    await db.execute(
        text(
            f"""
            INSERT INTO {SCHEMA}.vachaspati_concurrency_slots (account_id, request_id, expires_at)
            VALUES (:aid, :rid, now() + make_interval(mins => :mins))
            """
        ),
        {"aid": account_id, "rid": req_id, "mins": ttl_minutes},
    )
    await db.execute(
        text(
            f"""
            INSERT INTO {SCHEMA}.vachaspati_credit_reservations
              (request_id, account_id, capability, estimated_units, reserved_credits, wallet_reserved, status, expires_at)
            VALUES (:rid, :aid, :cap, :units, :credits, :wc, 'reserved', now() + make_interval(mins => :mins))
            """
        ),
        {
            "rid": req_id,
            "aid": account_id,
            "cap": capability,
            "units": units,
            "credits": credits,
            "wc": wallet_charge,
            "mins": ttl_minutes,
        },
    )
    await db.commit()
    CREDIT_RESERVATIONS_TOTAL.labels(capability=capability, outcome="reserved").inc()
    return Reservation(request_id=req_id, credits=credits, wallet_charge=wallet_charge)


async def finish_usage(
    db: AsyncSession,
    account_id: str,
    request_id: str,
    capability: Capability,
    units: int,
    charge: int,
    status_code: int,
    *,
    key_id: str | None = None,
    model_id: str | None = None,
    provider_model_id: str | None = None,
    failure_reason: str | None = None,
) -> None:
    """Settle or idempotently refund a reserved credit operation."""
    await db.execute(
        text(f"SELECT id FROM {SCHEMA}.vachaspati_accounts WHERE id = :aid FOR UPDATE"),
        {"aid": account_id},
    )
    await db.execute(
        text(f"DELETE FROM {SCHEMA}.vachaspati_concurrency_slots WHERE account_id = :aid AND request_id = :rid"),
        {"aid": account_id, "rid": request_id},
    )

    if 200 <= status_code < 300:
        await db.execute(
            text(
                f"""
                UPDATE {SCHEMA}.vachaspati_credit_reservations
                SET status = 'settled', actual_units = :units, settled_credits = :credits, reconciled_at = now()
                WHERE request_id = :rid AND account_id = :aid AND status = 'reserved'
                """
            ),
            {"rid": request_id, "aid": account_id, "units": units, "credits": charge},
        )
        await db.execute(
            text(
                f"""
                INSERT INTO {SCHEMA}.vachaspati_api_usage
                  (account_id, api_key_id, model_id, provider_model_id, request_id, units, credits, status_code)
                VALUES (:aid, :kid, :mid, :pmid, :rid, :units, :credits, :status)
                ON CONFLICT (request_id) DO NOTHING
                """
            ),
            {
                "aid": account_id,
                "kid": key_id,
                "mid": model_id,
                "pmid": provider_model_id,
                "rid": request_id,
                "units": units,
                "credits": charge,
                "status": status_code,
            },
        )
        await db.commit()
        return

    # Failure path: idempotent full refund of the reserved debit.
    debited = (
        await db.execute(
            text(
                f"""
                SELECT delta, wallet_delta
                FROM {SCHEMA}.vachaspati_credit_ledger
                WHERE account_id = :aid AND request_id = :rid AND reason = :reason
                LIMIT 1
                """
            ),
            {"aid": account_id, "rid": request_id, "reason": capability},
        )
    ).mappings().first()

    if debited:
        orig_delta = int(debited["delta"])
        orig_wallet = int(debited["wallet_delta"])
        refund_row = (
            await db.execute(
                text(
                    f"""
                    INSERT INTO {SCHEMA}.vachaspati_credit_ledger (account_id, delta, wallet_delta, reason, request_id)
                    VALUES (:aid, :delta, :wdelta, 'refund', :refund_rid)
                    ON CONFLICT (account_id, request_id) DO NOTHING
                    RETURNING id
                    """
                ),
                {
                    "aid": account_id,
                    "delta": -orig_delta,
                    "wdelta": -orig_wallet,
                    "refund_rid": f"refund:{request_id}",
                },
            )
        ).first()
        if refund_row and orig_wallet < 0:
            await db.execute(
                text(
                    f"""
                    UPDATE {SCHEMA}.vachaspati_accounts
                    SET wallet_credits = wallet_credits + :amount
                    WHERE id = :aid
                    """
                ),
                {"aid": account_id, "amount": -orig_wallet},
            )

    await db.execute(
        text(
            f"""
            UPDATE {SCHEMA}.vachaspati_credit_reservations
            SET status = 'refunded', actual_units = 0, settled_credits = 0,
                failure_reason = :reason, reconciled_at = now()
            WHERE request_id = :rid AND account_id = :aid AND status = 'reserved'
            """
        ),
        {"rid": request_id, "aid": account_id, "reason": (failure_reason or f"http_{status_code}")[:200]},
    )

    # BUG-01 FIX: credits is 0 on refunded failure; status_code is the real HTTP status.
    await db.execute(
        text(
            f"""
            INSERT INTO {SCHEMA}.vachaspati_api_usage
              (account_id, api_key_id, model_id, provider_model_id, request_id, units, credits, status_code)
            VALUES (:aid, :kid, :mid, :pmid, :rid, :units, 0, :status)
            ON CONFLICT (request_id) DO NOTHING
            """
        ),
        {
            "aid": account_id,
            "kid": key_id,
            "mid": model_id,
            "pmid": provider_model_id,
            "rid": request_id,
            "units": units,
            "status": status_code,
        },
    )
    await db.commit()


async def reconcile_expired_reservations(db: AsyncSession, limit: int = 100) -> int:
    """Refund and release orphaned reservations left by crashed workers or disconnected clients."""
    rows = (
        await db.execute(
            text(
                f"""
                SELECT request_id, account_id::text, capability, estimated_units, reserved_credits
                FROM {SCHEMA}.vachaspati_credit_reservations
                WHERE status = 'reserved' AND expires_at < now()
                ORDER BY expires_at ASC
                LIMIT :lim
                """
            ),
            {"lim": limit},
        )
    ).mappings().all()

    reconciled = 0
    for r in rows:
        await finish_usage(
            db,
            account_id=r["account_id"],
            request_id=r["request_id"],
            capability=r["capability"] if r["capability"] in ("agent", "stt", "tts") else "agent",
            units=int(r["estimated_units"]),
            charge=int(r["reserved_credits"]),
            status_code=504,
            failure_reason="reservation_expired_reconciled",
        )
        await db.execute(
            text(
                f"""
                UPDATE {SCHEMA}.vachaspati_credit_reservations
                SET status = 'expired'
                WHERE request_id = :rid AND status = 'refunded'
                """
            ),
            {"rid": r["request_id"]},
        )
        await db.commit()
        reconciled += 1

    # Clean up any dangling expired concurrency slots
    await db.execute(text(f"DELETE FROM {SCHEMA}.vachaspati_concurrency_slots WHERE expires_at < now()"))
    await db.commit()
    return reconciled
