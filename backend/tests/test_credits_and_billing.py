"""Real-PostgreSQL tests for atomic credits, concurrency, BUG-01 fix, Razorpay webhooks, and SEC-01 notification isolation."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json

import pytest
from httpx import AsyncClient
from sqlalchemy import text

from app.core.exceptions import QuotaError
from app.credits.service import (
    finish_usage,
    get_credit_balance,
    reconcile_expired_reservations,
    reserve_credits,
)
from app.database.session import SCHEMA, db_session


async def _create_account(client: AsyncClient, origin: dict[str, str], email: str, wallet: int = 0) -> str:
    r = await client.post(
        "/api/auth/register",
        headers=origin,
        json={"email": email, "password": "ValidPassword!1234", "displayName": "Billing User"},
    )
    assert r.status_code == 201
    async with db_session() as db:
        aid = (
            await db.execute(
                text(
                    f"""
                    SELECT a.id::text FROM {SCHEMA}.vachaspati_accounts a
                    JOIN {SCHEMA}.vachaspati_users u ON u.id = a.owner_id
                    WHERE u.email = :e
                    """
                ),
                {"e": email},
            )
        ).scalar_one()
        if wallet > 0:
            await db.execute(
                text(f"UPDATE {SCHEMA}.vachaspati_accounts SET wallet_credits = :w WHERE id = :aid"),
                {"w": wallet, "aid": aid},
            )
            await db.commit()
    return str(aid)


def _sign_webhook(raw_body: bytes, secret: str | None = None) -> str:
    from app.core.config import get_settings

    active = secret if secret is not None else get_settings().razorpay_webhook_secret
    return hmac.new(active.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()


@pytest.mark.asyncio
async def test_bug01_finish_usage_failure_records_zero_credits_and_real_status(
    client: AsyncClient, origin_headers: dict[str, str], clean_tables: None
) -> None:
    aid = await _create_account(client, origin_headers, "bug01@example.com")
    async with db_session() as db:
        res = await reserve_credits(db, aid, "agent", 1)
        await finish_usage(db, aid, res.request_id, "agent", 1, res.credits, 503, failure_reason="provider_down")
        row = (
            await db.execute(
                text(f"SELECT credits, status_code FROM {SCHEMA}.vachaspati_api_usage WHERE request_id = :r"),
                {"r": res.request_id},
            )
        ).mappings().one()
        assert int(row["credits"]) == 0
        assert int(row["status_code"]) == 503

        rstat = (
            await db.execute(
                text(f"SELECT status, settled_credits FROM {SCHEMA}.vachaspati_credit_reservations WHERE request_id = :r"),
                {"r": res.request_id},
            )
        ).mappings().one()
        assert rstat["status"] == "refunded"
        assert int(rstat["settled_credits"]) == 0


@pytest.mark.asyncio
async def test_concurrent_reservations_enforce_limit_and_no_negative_wallet(
    client: AsyncClient, origin_headers: dict[str, str], clean_tables: None
) -> None:
    aid = await _create_account(client, origin_headers, "race@example.com", wallet=5)
    # Starter plan has concurrency_limit=2; firing 6 concurrent reservations must let <=2 succeed.
    async def _try_reserve():
        async with db_session() as db:
            return await reserve_credits(db, aid, "agent", 1)

    results = await asyncio.gather(*[_try_reserve() for _ in range(6)], return_exceptions=True)
    ok = [r for r in results if not isinstance(r, BaseException)]
    errs = [r for r in results if isinstance(r, QuotaError)]
    assert len(ok) == 2
    assert len(errs) == 4
    async with db_session() as db:
        bal = await get_credit_balance(db, aid)
        assert bal is not None and int(bal["wallet_credits"]) >= 0


@pytest.mark.asyncio
async def test_expired_reservation_reconciliation_refunds_and_frees_slot(
    client: AsyncClient, origin_headers: dict[str, str], clean_tables: None
) -> None:
    aid = await _create_account(client, origin_headers, "reconcile@example.com", wallet=100)
    async with db_session() as db:
        res = await reserve_credits(db, aid, "agent", 1)
        await db.execute(
            text(
                f"UPDATE {SCHEMA}.vachaspati_credit_reservations SET expires_at = now() - interval '1 minute' WHERE request_id = :r"
            ),
            {"r": res.request_id},
        )
        await db.commit()
        count = await reconcile_expired_reservations(db)
        assert count == 1
        row = (
            await db.execute(
                text(f"SELECT status FROM {SCHEMA}.vachaspati_credit_reservations WHERE request_id = :r"),
                {"r": res.request_id},
            )
        ).one()
        assert row[0] == "expired"
        slots = (
            await db.execute(
                text(f"SELECT count(*) FROM {SCHEMA}.vachaspati_concurrency_slots WHERE account_id = :a"),
                {"a": aid},
            )
        ).scalar_one()
        assert int(slots) == 0


@pytest.mark.asyncio
async def test_razorpay_webhook_signature_idempotency_and_sec01_refund_isolation(
    client: AsyncClient, origin_headers: dict[str, str], clean_tables: None
) -> None:
    aid = await _create_account(client, origin_headers, "pay@example.com", wallet=0)

    # Seed package + pending order matching server-side amount
    async with db_session() as db:
        pkg_id = (
            await db.execute(
                text(
                    f"""
                    INSERT INTO {SCHEMA}.vachaspati_credit_packages (name, credits, price_paise, enabled)
                    VALUES ('Starter Pack', 500, 49900, true) RETURNING id::text
                    """
                )
            )
        ).scalar_one()
        uid = (
            await db.execute(
                text(f"SELECT id::text FROM {SCHEMA}.vachaspati_users WHERE email = 'pay@example.com'")
            )
        ).scalar_one()
        await db.execute(
            text(
                f"""
                INSERT INTO {SCHEMA}.vachaspati_payment_orders
                  (account_id, user_id, package_id, credits, amount_paise, currency, provider, provider_order_id, status)
                VALUES (:aid, :uid, :pid, 500, 49900, 'INR', 'razorpay', 'order_test_001', 'created')
                """
            ),
            {"aid": aid, "uid": uid, "pid": pkg_id},
        )
        await db.commit()

    captured_body = json.dumps(
        {
            "event": "payment.captured",
            "payload": {
                "payment": {
                    "entity": {
                        "id": "pay_test_001",
                        "order_id": "order_test_001",
                        "amount": 49900,
                        "currency": "INR",
                        "status": "captured",
                        "captured": True,
                    }
                }
            },
        }
    ).encode("utf-8")

    # 1. Invalid signature rejected (401)
    bad = await client.post(
        "/api/billing/webhook",
        content=captured_body,
        headers={"Content-Type": "application/json", "x-razorpay-signature": "0" * 64, "x-razorpay-event-id": "evt_bad_001"},
    )
    assert bad.status_code == 401

    # 2. Valid signature credits wallet EXACTLY ONCE
    sig = _sign_webhook(captured_body)
    ok1 = await client.post(
        "/api/billing/webhook",
        content=captured_body,
        headers={"Content-Type": "application/json", "x-razorpay-signature": sig, "x-razorpay-event-id": "evt_cap_001"},
    )
    assert ok1.status_code == 200 and ok1.json().get("duplicate") is not True

    # 3. Duplicate delivery is ignored idempotently
    ok2 = await client.post(
        "/api/billing/webhook",
        content=captured_body,
        headers={"Content-Type": "application/json", "x-razorpay-signature": sig, "x-razorpay-event-id": "evt_cap_001"},
    )
    assert ok2.status_code == 200 and ok2.json().get("duplicate") is True

    async with db_session() as db:
        wallet = (
            await db.execute(
                text(f"SELECT wallet_credits FROM {SCHEMA}.vachaspati_accounts WHERE id = :aid"),
                {"aid": aid},
            )
        ).scalar_one()
        assert int(wallet) == 500

    # 4. Refund webhook creates INTERNAL incident (public_visible=false) — SEC-01 verification!
    refund_body = json.dumps({"event": "refund.created", "payload": {}}).encode("utf-8")
    rsig = _sign_webhook(refund_body)
    r_resp = await client.post(
        "/api/billing/webhook",
        content=refund_body,
        headers={"Content-Type": "application/json", "x-razorpay-signature": rsig, "x-razorpay-event-id": "evt_ref_001"},
    )
    assert r_resp.status_code == 200

    notifs = await client.get("/api/console/notifications")
    assert notifs.status_code == 200
    assert notifs.json()["unread_count"] == 0
    assert all("refund" not in n["title"].lower() for n in notifs.json()["notifications"])
