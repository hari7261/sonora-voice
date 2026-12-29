"""Razorpay server-side billing orders and raw-body HMAC-SHA256 webhook verification."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re

import httpx
from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import WorkspaceContext, require_safe_origin, workspace_roles
from app.core.config import get_settings
from app.core.exceptions import AppError, AuthError, NotFoundError, ServiceUnavailableError
from app.core.metrics import PAYMENT_WEBHOOKS_TOTAL
from app.core.security import valid_uuid
from app.database.session import SCHEMA, get_db

router = APIRouter(tags=["billing"])

_HEX_64_RE = re.compile(r"^[a-f0-9]{64}$", re.IGNORECASE)
_EVENT_ID_RE = re.compile(r"^[A-Za-z0-9_-]{6,120}$")


def verify_razorpay_signature(raw_body: bytes, header_signature: str) -> bool:
    secret = get_settings().razorpay_webhook_secret
    if not secret or not header_signature or not _HEX_64_RE.match(header_signature):
        return False
    expected = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected.lower(), header_signature.lower())


async def create_razorpay_order(amount_paise: int, receipt: str) -> dict[str, object]:
    settings = get_settings()
    if not settings.razorpay_key_id or not settings.razorpay_key_secret:
        raise ServiceUnavailableError("PAYMENT_NOT_CONFIGURED")
    auth_str = base64.b64encode(
        f"{settings.razorpay_key_id}:{settings.razorpay_key_secret}".encode()
    ).decode("ascii")
    async with httpx.AsyncClient(timeout=12.0) as client:
        resp = await client.post(
            "https://api.razorpay.com/v1/orders",
            headers={"Authorization": f"Basic {auth_str}", "Content-Type": "application/json"},
            json={"amount": amount_paise, "currency": "INR", "receipt": receipt, "payment_capture": 1},
        )
    if resp.status_code >= 400:
        raise ServiceUnavailableError(f"RAZORPAY_ORDER_{resp.status_code}")
    body = resp.json()
    if not body.get("id") or body.get("amount") != amount_paise or body.get("currency") != "INR":
        raise ServiceUnavailableError("RAZORPAY_ORDER_INVALID")
    return {"id": body["id"], "amount": body["amount"], "currency": body["currency"]}


class CreateOrderRequest(BaseModel):
    package_id: str = ""


@router.get("/api/billing/packages")
async def list_packages(db: AsyncSession = Depends(get_db)) -> JSONResponse:
    rows = (
        await db.execute(
            text(
                f"""
                SELECT id::text, name, description, credits, price_paise, currency
                FROM {SCHEMA}.vachaspati_credit_packages
                WHERE enabled = true ORDER BY price_paise ASC
                """
            )
        )
    ).mappings().all()
    return JSONResponse(
        {
            "packages": [dict(r) for r in rows],
            "checkout_available": get_settings().razorpay_configured,
        },
        headers={"Cache-Control": "no-store"},
    )


@router.get(
    "/api/console/plans",
    dependencies=[Depends(workspace_roles("owner", "admin", "developer", "viewer"))],
)
async def list_console_plans(db: AsyncSession = Depends(get_db)) -> JSONResponse:
    rows = (
        await db.execute(
            text(
                f"""
                SELECT code, name, monthly_credits, daily_limit, weekly_limit, monthly_limit, concurrency_limit
                FROM {SCHEMA}.vachaspati_plans
                WHERE enabled = true ORDER BY monthly_credits ASC
                """
            )
        )
    ).mappings().all()
    return JSONResponse({"plans": [dict(r) for r in rows]}, headers={"Cache-Control": "no-store"})


@router.get("/api/billing/orders")
async def list_orders(
    ws: WorkspaceContext = Depends(workspace_roles("owner", "admin", "developer", "viewer")),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    rows = (
        await db.execute(
            text(
                f"""
                SELECT id::text, package_id::text, credits, amount_paise, currency, status,
                       created_at::text, paid_at::text
                FROM {SCHEMA}.vachaspati_payment_orders
                WHERE account_id = :aid
                ORDER BY created_at DESC LIMIT 30
                """
            ),
            {"aid": ws.account_id},
        )
    ).mappings().all()
    return JSONResponse({"orders": [dict(r) for r in rows]}, headers={"Cache-Control": "no-store"})


@router.post("/api/billing/orders", dependencies=[Depends(require_safe_origin)])
async def create_order(
    payload: CreateOrderRequest,
    ws: WorkspaceContext = Depends(workspace_roles("owner", "admin")),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    if not get_settings().razorpay_configured:
        raise ServiceUnavailableError("Payment provider is not configured")
    if not valid_uuid(payload.package_id):
        raise AppError("Valid credit package required", 400)

    pkg = (
        await db.execute(
            text(
                f"""
                SELECT id::text, credits, price_paise, currency
                FROM {SCHEMA}.vachaspati_credit_packages
                WHERE id = :pid AND enabled = true
                """
            ),
            {"pid": payload.package_id},
        )
    ).mappings().first()
    if not pkg:
        raise NotFoundError("Package unavailable")

    recent_count = int(
        (
            await db.execute(
                text(
                    f"""
                    SELECT count(*) FROM {SCHEMA}.vachaspati_payment_orders
                    WHERE account_id = :aid AND created_at > now() - interval '1 hour'
                    """
                ),
                {"aid": ws.account_id},
            )
        ).scalar_one()
    )
    if recent_count >= 10:
        raise AppError("Too many new payment orders", 429)

    local_id = (
        await db.execute(
            text(
                f"""
                INSERT INTO {SCHEMA}.vachaspati_payment_orders
                  (account_id, user_id, package_id, credits, amount_paise, currency, provider)
                VALUES (:aid, :uid, :pid, :credits, :amount, :currency, 'razorpay')
                RETURNING id::text
                """
            ),
            {
                "aid": ws.account_id,
                "uid": ws.user_id,
                "pid": pkg["id"],
                "credits": int(pkg["credits"]),
                "amount": int(pkg["price_paise"]),
                "currency": pkg["currency"],
            },
        )
    ).scalar_one()
    await db.commit()

    try:
        remote = await create_razorpay_order(int(pkg["price_paise"]), local_id)
        await db.execute(
            text(
                f"""
                UPDATE {SCHEMA}.vachaspati_payment_orders
                SET provider_order_id = :poid, status = 'created'
                WHERE id = :id
                """
            ),
            {"id": local_id, "poid": remote["id"]},
        )
        await db.commit()
        return JSONResponse(
            {
                "order_id": remote["id"],
                "local_order_id": local_id,
                "key_id": get_settings().razorpay_key_id,
                "amount": remote["amount"],
                "currency": remote["currency"],
            },
            status_code=201,
            headers={"Cache-Control": "no-store"},
        )
    except Exception:
        await db.execute(
            text(
                f"""
                UPDATE {SCHEMA}.vachaspati_payment_orders
                SET status = 'failed'
                WHERE id = :id AND status = 'pending'
                """
            ),
            {"id": local_id},
        )
        await db.commit()
        raise ServiceUnavailableError("Unable to initialize checkout") from None


@router.post("/api/billing/webhook")
async def razorpay_webhook(request: Request, db: AsyncSession = Depends(get_db)) -> JSONResponse:
    content_length = int(request.headers.get("content-length") or 0)
    if content_length > 256_000:
        raise AppError("Request too large", 413)
    raw = await request.body()
    if len(raw) > 256_000:
        raise AppError("Request too large", 413)

    signature = request.headers.get("x-razorpay-signature", "")
    if not verify_razorpay_signature(raw, signature):
        PAYMENT_WEBHOOKS_TOTAL.labels(event="unknown", outcome="invalid_signature").inc()
        raise AuthError("Invalid signature", status_code=401)

    event_id = request.headers.get("x-razorpay-event-id", "")
    if not _EVENT_ID_RE.match(event_id):
        raise AppError("Missing event ID", 400)

    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise AppError("Invalid JSON", 400) from None

    event = str(payload.get("event") or "")
    payment = ((payload.get("payload") or {}).get("payment") or {}).get("entity") or {}

    inserted = (
        await db.execute(
            text(
                f"""
                INSERT INTO {SCHEMA}.vachaspati_payment_events (provider, event_id, event_type)
                VALUES ('razorpay', :eid, :etype)
                ON CONFLICT (event_id) DO NOTHING
                RETURNING id
                """
            ),
            {"eid": event_id, "etype": event},
        )
    ).first()
    if not inserted:
        await db.commit()
        PAYMENT_WEBHOOKS_TOTAL.labels(event=event, outcome="duplicate").inc()
        return JSONResponse({"ok": True, "duplicate": True})

    if (
        event == "payment.captured"
        and payment.get("id")
        and payment.get("order_id")
        and payment.get("status") == "captured"
        and payment.get("captured") is True
    ):
        order = (
            await db.execute(
                text(
                    f"""
                    SELECT id::text, account_id::text, credits, amount_paise, currency, status
                    FROM {SCHEMA}.vachaspati_payment_orders
                    WHERE provider = 'razorpay' AND provider_order_id = :poid
                    FOR UPDATE
                    """
                ),
                {"poid": payment["order_id"]},
            )
        ).mappings().first()
        if (
            order
            and order["status"] != "paid"
            and int(order["amount_paise"]) == int(payment.get("amount", -1))
            and str(order["currency"]).strip() == str(payment.get("currency", "")).strip()
        ):
            await db.execute(
                text(
                    f"""
                    UPDATE {SCHEMA}.vachaspati_payment_orders
                    SET status = 'paid', provider_payment_id = :ppid, paid_at = now()
                    WHERE id = :oid
                    """
                ),
                {"oid": order["id"], "ppid": payment["id"]},
            )
            await db.execute(
                text(
                    f"""
                    UPDATE {SCHEMA}.vachaspati_accounts
                    SET wallet_credits = wallet_credits + :credits
                    WHERE id = :aid
                    """
                ),
                {"aid": order["account_id"], "credits": int(order["credits"])},
            )
            await db.execute(
                text(
                    f"""
                    INSERT INTO {SCHEMA}.vachaspati_credit_ledger
                      (account_id, delta, wallet_delta, reason, request_id)
                    VALUES (:aid, :credits, :credits, 'payment_purchase', :rid)
                    """
                ),
                {
                    "aid": order["account_id"],
                    "credits": int(order["credits"]),
                    "rid": f"payment:{order['id']}",
                },
            )
            await db.execute(
                text(
                    f"""
                    UPDATE {SCHEMA}.vachaspati_payment_events
                    SET order_id = :oid WHERE event_id = :eid
                    """
                ),
                {"oid": order["id"], "eid": event_id},
            )
            PAYMENT_WEBHOOKS_TOTAL.labels(event=event, outcome="credited").inc()
        else:
            PAYMENT_WEBHOOKS_TOTAL.labels(event=event, outcome="ignored_mismatch").inc()
    elif event == "payment.failed" and payment.get("order_id"):
        await db.execute(
            text(
                f"""
                UPDATE {SCHEMA}.vachaspati_payment_orders
                SET status = 'failed'
                WHERE provider_order_id = :poid AND status IN ('pending', 'created')
                """
            ),
            {"poid": payment["order_id"]},
        )
        PAYMENT_WEBHOOKS_TOTAL.labels(event=event, outcome="failed_recorded").inc()
    elif event.startswith("refund."):
        # SEC-01 FIX: internal refund incidents are NEVER public_visible to customers.
        details = json.dumps({"event_id": event_id, "type": event})[:1500]
        await db.execute(
            text(
                f"""
                INSERT INTO {SCHEMA}.vachaspati_service_incidents (title, details, severity, public_visible)
                VALUES ('Razorpay refund review', :details, 'high', false)
                """
            ),
            {"details": details},
        )
        PAYMENT_WEBHOOKS_TOTAL.labels(event=event, outcome="refund_flagged").inc()

    await db.commit()
    return JSONResponse({"ok": True})
