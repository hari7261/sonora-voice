"""Super Admin control plane router (full parity + voice sessions, reservations, costs, SEC-04 redaction)."""

from __future__ import annotations

import json
import re
import uuid
from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin.auth_router import write_audit
from app.auth.dependencies import require_admin_roles, require_safe_origin
from app.auth.service import get_platform_flag
from app.core.config import get_settings
from app.core.exceptions import AppError, ConflictError, ForbiddenError, NotFoundError
from app.core.logging import redact_mapping
from app.core.security import valid_uuid
from app.credits.service import reconcile_expired_reservations
from app.database.session import SCHEMA, get_db
from app.providers.openrouter import clear_fallback_caches, sync_free_fallback_registry
from app.providers.openrouter_utils import MODEL_ID_PATTERN
from app.providers.router import actual_service_health, record_service_health

router = APIRouter(prefix="/api/admin", tags=["admin"])

VALID_ADMIN_ROLES = {"superadmin", "operations", "support", "finance", "analyst"}
_MODEL_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{2,75}$")
_PLAN_CODE_RE = re.compile(r"^[a-z0-9_-]{2,40}$")

READ_ACL: dict[str, tuple[str, ...]] = {
    "overview": ("superadmin", "operations", "support", "finance", "analyst"),
    "users": ("superadmin", "operations", "support", "analyst"),
    "admins": ("superadmin",),
    "accounts": ("superadmin", "operations", "support", "finance", "analyst"),
    "agents": ("superadmin", "operations", "support", "analyst"),
    "models": ("superadmin", "operations", "analyst"),
    "plans": ("superadmin", "finance", "analyst"),
    "rates": ("superadmin", "finance", "analyst"),
    "packages": ("superadmin", "finance", "analyst"),
    "payments": ("superadmin", "finance", "analyst"),
    "usage": ("superadmin", "operations", "finance", "analyst"),
    "api_keys": ("superadmin", "operations", "support"),
    "settings": ("superadmin", "operations", "analyst"),
    "incidents": ("superadmin", "operations", "support", "analyst"),
    "audit": ("superadmin", "analyst"),
    "tickets": ("superadmin", "operations", "support", "analyst"),
    "announcements": ("superadmin", "operations", "analyst"),
    "health": ("superadmin", "operations", "analyst"),
}

CREATE_ACL: dict[str, tuple[str, ...]] = {
    "models": ("superadmin", "operations"),
    "plans": ("superadmin", "finance"),
    "packages": ("superadmin", "finance"),
    "incidents": ("superadmin", "operations", "support"),
    "admins": ("superadmin",),
    "announcements": ("superadmin", "operations"),
}

UPDATE_ACL: dict[str, tuple[str, ...]] = {
    "users": ("superadmin", "support"),
    "admins": ("superadmin",),
    "agents": ("superadmin", "operations"),
    "models": ("superadmin", "operations"),
    "plans": ("superadmin", "finance"),
    "rates": ("superadmin", "finance"),
    "packages": ("superadmin", "finance"),
    "accounts": ("superadmin", "finance"),
    "api_keys": ("superadmin", "operations"),
    "settings": ("superadmin", "operations"),
    "incidents": ("superadmin", "operations", "support"),
    "announcements": ("superadmin", "operations"),
    "tickets": ("superadmin", "operations", "support"),
}

READ_QUERIES: dict[str, str] = {
    "users": f"SELECT id::text, email, display_name, email_verified_at::text, disabled_at::text, created_at::text FROM {SCHEMA}.vachaspati_users ORDER BY created_at DESC LIMIT :lim OFFSET :off",
    "admins": f"SELECT r.user_id::text, u.email, u.display_name, r.role, r.active, r.created_at::text, m.confirmed_at::text AS mfa_enabled_at FROM {SCHEMA}.vachaspati_admin_roles r JOIN {SCHEMA}.vachaspati_users u ON u.id = r.user_id LEFT JOIN {SCHEMA}.vachaspati_admin_mfa m ON m.user_id = r.user_id ORDER BY r.created_at DESC LIMIT :lim OFFSET :off",
    "accounts": f"SELECT a.id::text, a.name, a.owner_id::text, u.email AS owner_email, p.name AS plan_name, a.wallet_credits, a.created_at::text FROM {SCHEMA}.vachaspati_accounts a JOIN {SCHEMA}.vachaspati_users u ON u.id = a.owner_id LEFT JOIN {SCHEMA}.vachaspati_plans p ON p.id = a.plan_id ORDER BY a.created_at DESC LIMIT :lim OFFSET :off",
    "agents": f"SELECT id::text, name, account_id::text, status, llm_model, language_code, created_at::text FROM {SCHEMA}.vachaspati_agents ORDER BY created_at DESC LIMIT :lim OFFSET :off",
    "models": f"SELECT id, name, capability, description, enabled, config, created_at::text FROM {SCHEMA}.vachaspati_voice_models ORDER BY name LIMIT :lim OFFSET :off",
    "plans": f"SELECT id::text, code, name, monthly_credits, daily_limit, weekly_limit, monthly_limit, concurrency_limit, enabled FROM {SCHEMA}.vachaspati_plans ORDER BY monthly_credits LIMIT :lim OFFSET :off",
    "rates": f"SELECT id::text, capability, unit_size, credits_per_unit, enabled, updated_at::text FROM {SCHEMA}.vachaspati_rates ORDER BY capability LIMIT :lim OFFSET :off",
    "packages": f"SELECT id::text, name, description, credits, price_paise, currency, enabled, created_at::text FROM {SCHEMA}.vachaspati_credit_packages ORDER BY price_paise LIMIT :lim OFFSET :off",
    "payments": f"SELECT id::text, account_id::text, user_id::text, package_id::text, credits, amount_paise, currency, provider, status, provider_order_id, provider_payment_id, created_at::text, paid_at::text FROM {SCHEMA}.vachaspati_payment_orders ORDER BY created_at DESC LIMIT :lim OFFSET :off",
    "usage": f"SELECT id::text, account_id::text, api_key_id::text, model_id, provider_model_id, request_id, units, credits, status_code, created_at::text FROM {SCHEMA}.vachaspati_api_usage ORDER BY created_at DESC LIMIT :lim OFFSET :off",
    "api_keys": f"SELECT id::text, account_id::text, label, key_prefix, scopes, created_at::text, expires_at::text, revoked_at::text FROM {SCHEMA}.vachaspati_api_keys ORDER BY created_at DESC LIMIT :lim OFFSET :off",
    "settings": f"SELECT key, value, description, updated_at::text FROM {SCHEMA}.vachaspati_platform_settings ORDER BY key LIMIT :lim OFFSET :off",
    "incidents": f"SELECT id::text, title, details, severity, status, public_visible, created_at::text, resolved_at::text FROM {SCHEMA}.vachaspati_service_incidents ORDER BY created_at DESC LIMIT :lim OFFSET :off",
    "tickets": f"SELECT t.id::text, t.account_id::text, t.subject, t.category, t.priority, t.status, t.assigned_to::text, u.email AS customer, t.updated_at::text FROM {SCHEMA}.vachaspati_support_tickets t JOIN {SCHEMA}.vachaspati_users u ON u.id = t.opened_by ORDER BY t.updated_at DESC LIMIT :lim OFFSET :off",
    "announcements": f"SELECT id::text, title, content, audience, published, created_at::text, updated_at::text FROM {SCHEMA}.vachaspati_announcements ORDER BY created_at DESC LIMIT :lim OFFSET :off",
    "audit": f"SELECT a.id, a.actor_id::text, u.email AS actor_email, a.action, a.target_type, a.target_id, a.details, a.created_at::text FROM {SCHEMA}.vachaspati_admin_audit a LEFT JOIN {SCHEMA}.vachaspati_users u ON u.id = a.actor_id ORDER BY a.id DESC LIMIT :lim OFFSET :off",
}


# --- Dedicated routes MUST be registered before dynamic /{resource} routes ---

@router.get("/openrouter-fallbacks")
async def list_fallbacks(request: Request, db: AsyncSession = Depends(get_db)) -> JSONResponse:
    await require_admin_roles(request, db, ("superadmin", "operations", "analyst"))
    rows = (
        await db.execute(
            text(
                f"""
                SELECT model_id, name, priority, enabled, catalog_available,
                       context_length, prompt_price::text, completion_price::text,
                       last_verified_at::text, updated_at::text
                FROM {SCHEMA}.vachaspati_openrouter_fallbacks
                ORDER BY priority, model_id LIMIT 250
                """
            )
        )
    ).mappings().all()
    return JSONResponse({"data": [dict(r) for r in rows]}, headers={"Cache-Control": "no-store"})


@router.post("/openrouter-fallbacks", dependencies=[Depends(require_safe_origin)])
async def sync_fallbacks(request: Request, db: AsyncSession = Depends(get_db)) -> JSONResponse:
    admin = await require_admin_roles(request, db, ("superadmin", "operations"))
    body = await request.json()
    if not isinstance(body, dict) or body.get("action") != "sync":
        raise AppError("Expected action: sync", 400)
    result = await sync_free_fallback_registry(db)
    await write_audit(db, admin.user_id, "openrouter.fallbacks.synced", "openrouter_fallbacks", None, result)
    await db.commit()
    return JSONResponse({"ok": True, **result}, headers={"Cache-Control": "no-store"})


@router.patch("/openrouter-fallbacks", dependencies=[Depends(require_safe_origin)])
async def update_fallback(request: Request, db: AsyncSession = Depends(get_db)) -> JSONResponse:
    admin = await require_admin_roles(request, db, ("superadmin", "operations"))
    body = await request.json()
    model_id = str(body.get("modelId") or "").strip() if isinstance(body, dict) else ""
    if not model_id or len(model_id) > 140 or not MODEL_ID_PATTERN.match(model_id):
        raise AppError("Invalid model identifier", 400)
    enabled = body.get("enabled") if isinstance(body.get("enabled"), bool) else None
    priority = body.get("priority") if isinstance(body.get("priority"), int) and not isinstance(body.get("priority"), bool) else None
    if enabled is None and priority is None:
        raise AppError("Specify enabled or priority", 400)
    if priority is not None and not (1 <= priority <= 100000):
        raise AppError("Priority must be between 1 and 100000", 400)
    res = await db.execute(
        text(
            f"""
            UPDATE {SCHEMA}.vachaspati_openrouter_fallbacks
            SET enabled = COALESCE(:en, enabled),
                priority = COALESCE(:pr, priority),
                updated_at = now()
            WHERE model_id = :mid
            RETURNING model_id
            """
        ),
        {"mid": model_id, "en": enabled, "pr": priority},
    )
    if res.first() is None:
        raise NotFoundError("Model is not registered. Refresh the catalog.")
    await write_audit(
        db, admin.user_id, "openrouter.fallback.updated", "openrouter_fallback", model_id,
        {"enabled": enabled, "priority": priority},
    )
    await db.commit()
    await clear_fallback_caches()
    return JSONResponse({"ok": True})


@router.get("/support/{ticket_id}")
async def admin_get_ticket(
    ticket_id: str, request: Request, db: AsyncSession = Depends(get_db)
) -> JSONResponse:
    await require_admin_roles(request, db, ("superadmin", "operations", "support"))
    if not valid_uuid(ticket_id):
        raise AppError("Invalid ticket ID", 400)
    ticket = (
        await db.execute(
            text(
                f"""
                SELECT id::text, subject, category, priority, status,
                       account_id::text, opened_by::text, assigned_to::text, created_at::text
                FROM {SCHEMA}.vachaspati_support_tickets WHERE id = :tid
                """
            ),
            {"tid": ticket_id},
        )
    ).mappings().first()
    if not ticket:
        raise NotFoundError("Ticket not found")
    messages = (
        await db.execute(
            text(
                f"""
                SELECT m.id::text, m.author_id::text, u.email, m.internal, m.content, m.created_at::text
                FROM {SCHEMA}.vachaspati_support_messages m
                JOIN {SCHEMA}.vachaspati_users u ON u.id = m.author_id
                WHERE m.ticket_id = :tid
                ORDER BY m.created_at ASC LIMIT 300
                """
            ),
            {"tid": ticket_id},
        )
    ).mappings().all()
    return JSONResponse({"ticket": dict(ticket), "messages": [dict(m) for m in messages]})


@router.post("/support/{ticket_id}", dependencies=[Depends(require_safe_origin)])
async def admin_reply_ticket(
    ticket_id: str, request: Request, db: AsyncSession = Depends(get_db)
) -> JSONResponse:
    admin = await require_admin_roles(request, db, ("superadmin", "operations", "support"))
    if not valid_uuid(ticket_id):
        raise AppError("Invalid ticket ID", 400)
    body = await request.json()
    message = str(body.get("message") or "").strip() if isinstance(body, dict) else ""
    next_status = str(body.get("status") or "in_progress") if isinstance(body, dict) else "in_progress"
    is_internal = bool(body.get("internal") is True) if isinstance(body, dict) else False
    if not message or len(message) > 10000 or next_status not in ("open", "in_progress", "waiting_customer", "resolved", "closed"):
        raise AppError("Invalid reply or status", 400)

    updated = await db.execute(
        text(
            f"""
            UPDATE {SCHEMA}.vachaspati_support_tickets
            SET status = :st, assigned_to = :aid, updated_at = now(),
                resolved_at = CASE WHEN :st IN ('resolved', 'closed') THEN now() ELSE NULL END
            WHERE id = :tid RETURNING id
            """
        ),
        {"tid": ticket_id, "st": next_status, "aid": admin.user_id},
    )
    if updated.first() is None:
        raise NotFoundError("Ticket not found")
    await db.execute(
        text(
            f"""
            INSERT INTO {SCHEMA}.vachaspati_support_messages (ticket_id, author_id, content, internal)
            VALUES (:tid, :aid, :content, :internal)
            """
        ),
        {"tid": ticket_id, "aid": admin.user_id, "content": message, "internal": is_internal},
    )
    await write_audit(
        db, admin.user_id, "ticket.replied", "support_ticket", ticket_id,
        {"status": next_status, "internal": is_internal},
    )
    await db.commit()
    return JSONResponse({"ok": True})


@router.get("/voice-sessions")
async def admin_voice_sessions(
    request: Request, db: AsyncSession = Depends(get_db)
) -> JSONResponse:
    await require_admin_roles(request, db, ("superadmin", "operations", "analyst"))
    rows = (
        await db.execute(
            text(
                f"""
                SELECT id::text, account_id::text, agent_id::text, room_name, status, transport,
                       worker_id, asr_provider, llm_model, tts_provider, duration_seconds,
                       interruption_count, first_response_ms, asr_latency_ms, llm_ttft_ms,
                       tts_ttfb_ms, credits_charged, end_reason, started_at::text, ended_at::text
                FROM {SCHEMA}.vachaspati_voice_sessions
                ORDER BY started_at DESC LIMIT 100
                """
            )
        )
    ).mappings().all()
    active_count = sum(1 for r in rows if r["status"] in ("created", "active"))
    return JSONResponse(
        {"data": [dict(r) for r in rows], "active_count": active_count},
        headers={"Cache-Control": "no-store"},
    )


@router.get("/reservations")
async def admin_list_reservations(request: Request, db: AsyncSession = Depends(get_db)) -> JSONResponse:
    await require_admin_roles(request, db, ("superadmin", "finance", "analyst"))
    rows = (
        await db.execute(
            text(
                f"""
                SELECT id::text, request_id, account_id::text, capability, estimated_units,
                       actual_units, reserved_credits, wallet_reserved, settled_credits,
                       status, failure_reason, expires_at::text, created_at::text, reconciled_at::text
                FROM {SCHEMA}.vachaspati_credit_reservations
                ORDER BY created_at DESC LIMIT 100
                """
            )
        )
    ).mappings().all()
    return JSONResponse({"data": [dict(r) for r in rows]}, headers={"Cache-Control": "no-store"})


@router.post("/reservations", dependencies=[Depends(require_safe_origin)])
async def admin_reconcile_reservations(request: Request, db: AsyncSession = Depends(get_db)) -> JSONResponse:
    admin = await require_admin_roles(request, db, ("superadmin", "finance"))
    reconciled = await reconcile_expired_reservations(db)
    await write_audit(db, admin.user_id, "reservations.reconciled", "reservations", None, {"count": reconciled})
    await db.commit()
    return JSONResponse({"ok": True, "reconciled": reconciled})


@router.get("/costs")
async def admin_costs(request: Request, db: AsyncSession = Depends(get_db)) -> JSONResponse:
    await require_admin_roles(request, db, ("superadmin", "finance", "analyst"))
    rows = (
        await db.execute(
            text(
                f"""
                SELECT id, category, unit_label, cost_usd_per_unit::text, notes, updated_at::text
                FROM {SCHEMA}.vachaspati_provider_costs
                ORDER BY category, id
                """
            )
        )
    ).mappings().all()
    return JSONResponse({"data": [dict(r) for r in rows]}, headers={"Cache-Control": "no-store"})


# --- Generic RBAC resource endpoints matching legacy /api/admin/[resource] ---

@router.get("/{resource}")
async def admin_get_resource(
    resource: str,
    request: Request,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=100000),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    allowed = READ_ACL.get(resource)
    if not allowed:
        raise NotFoundError("Not found")
    await require_admin_roles(request, db, allowed)

    if resource == "health":
        checks = await record_service_health(db)
        return JSONResponse({"data": checks}, headers={"Cache-Control": "no-store"})

    if resource == "overview":
        stats = (
            await db.execute(
                text(
                    f"""
                    SELECT
                      (SELECT count(*) FROM {SCHEMA}.vachaspati_users)::int AS users,
                      (SELECT count(*) FROM {SCHEMA}.vachaspati_accounts)::int AS workspaces,
                      (SELECT count(*) FROM {SCHEMA}.vachaspati_agents)::int AS agents,
                      (SELECT count(*) FROM {SCHEMA}.vachaspati_agents WHERE status = 'active')::int AS live_agents,
                      (SELECT count(*) FROM {SCHEMA}.vachaspati_conversations)::int AS conversations,
                      (SELECT count(*) FROM {SCHEMA}.vachaspati_api_keys WHERE revoked_at IS NULL)::int AS active_keys,
                      (SELECT count(*) FROM {SCHEMA}.vachaspati_api_usage WHERE created_at > now() - interval '24 hours')::int AS requests_24h,
                      (SELECT COALESCE(sum(credits), 0) FROM {SCHEMA}.vachaspati_api_usage WHERE created_at > now() - interval '24 hours')::bigint AS credits_24h,
                      (SELECT COALESCE(sum(amount_paise), 0) FROM {SCHEMA}.vachaspati_payment_orders WHERE status = 'paid')::bigint AS revenue_paise,
                      (SELECT count(*) FROM {SCHEMA}.vachaspati_service_incidents WHERE status <> 'resolved')::int AS open_incidents,
                      (SELECT count(*) FROM {SCHEMA}.vachaspati_voice_sessions WHERE status IN ('created','active'))::int AS active_voice_sessions,
                      (SELECT count(*) FROM {SCHEMA}.vachaspati_credit_reservations WHERE status = 'reserved' AND expires_at < now())::int AS expired_reservations
                    """
                )
            )
        ).mappings().one()
        settings = get_settings()
        return JSONResponse(
            {
                "stats": dict(stats),
                "integrations": {
                    "database": True,
                    "redis": bool(settings.redis_url),
                    "openrouter": bool(settings.openrouter_api_key),
                    "sherpa": settings.voice_ready,
                    "livekit": settings.livekit_configured,
                    "payment": settings.razorpay_configured,
                    "email": settings.email_configured,
                },
            },
            headers={"Cache-Control": "no-store"},
        )

    rows = (await db.execute(text(READ_QUERIES[resource]), {"lim": limit, "off": offset})).mappings().all()
    return JSONResponse(
        {"data": [dict(r) for r in rows], "limit": limit, "offset": offset},
        headers={"Cache-Control": "no-store"},
    )


@router.post("/{resource}", dependencies=[Depends(require_safe_origin)])
async def admin_create_resource(
    resource: str, request: Request, db: AsyncSession = Depends(get_db)
) -> JSONResponse:
    allowed = CREATE_ACL.get(resource)
    if not allowed:
        raise NotFoundError("Not found")
    admin = await require_admin_roles(request, db, allowed)
    b = await request.json()
    if not isinstance(b, dict):
        raise AppError("Invalid JSON", 400)
    name = str(b.get("name") or "").strip()
    created_id: str | None = None
    action = ""
    extra: dict[str, Any] = {}

    try:
        if resource == "models":
            mid = str(b.get("id") or "").strip()
            cap = str(b.get("capability") or "").strip()
            desc = str(b.get("description") or "").strip()
            cfg = b.get("config") if isinstance(b.get("config"), dict) else {}
            if not _MODEL_SLUG_RE.match(mid) or not name or len(name) > 120 or cap not in ("stt", "tts", "agent", "v2v", "multilingual") or len(desc) > 2000:
                raise AppError("Invalid model", 400)
            created_id = (
                await db.execute(
                    text(
                        f"""
                        INSERT INTO {SCHEMA}.vachaspati_voice_models (id, name, capability, description, enabled, config)
                        VALUES (:id, :name, :cap, :desc, false, CAST(:cfg AS jsonb)) RETURNING id
                        """
                    ),
                    {"id": mid, "name": name, "cap": cap, "desc": desc, "cfg": json.dumps(cfg)},
                )
            ).scalar_one()
            action = "model.created"
            extra = {"id": created_id}
        elif resource == "plans":
            code = str(b.get("code") or "").strip()
            fields = ("monthly_credits", "daily_limit", "weekly_limit", "monthly_limit", "concurrency_limit")
            if not _PLAN_CODE_RE.match(code) or not name or len(name) > 100:
                raise AppError("Invalid plan values", 400)
            vals = {}
            for f in fields:
                v = b.get(f)
                if not isinstance(v, int) or isinstance(v, bool) or v < (1 if f == "concurrency_limit" else 0):
                    raise AppError("Invalid plan values", 400)
                vals[f] = v
            created_id = (
                await db.execute(
                    text(
                        f"""
                        INSERT INTO {SCHEMA}.vachaspati_plans
                          (code, name, monthly_credits, daily_limit, weekly_limit, monthly_limit, concurrency_limit, enabled)
                        VALUES (:code, :name, :monthly_credits, :daily_limit, :weekly_limit, :monthly_limit, :concurrency_limit, false)
                        RETURNING id::text
                        """
                    ),
                    {"code": code, "name": name, **vals},
                )
            ).scalar_one()
            action = "plan.created"
            extra = {"id": created_id}
        elif resource == "packages":
            credits = b.get("credits")
            price_paise = b.get("price_paise")
            if (
                not name
                or len(name) > 100
                or not isinstance(credits, int)
                or isinstance(credits, bool)
                or credits < 1
                or not isinstance(price_paise, int)
                or isinstance(price_paise, bool)
                or price_paise < 100
            ):
                raise AppError("Invalid package values", 400)
            created_id = (
                await db.execute(
                    text(
                        f"""
                        INSERT INTO {SCHEMA}.vachaspati_credit_packages (name, description, credits, price_paise, enabled)
                        VALUES (:name, :desc, :credits, :price, false) RETURNING id::text
                        """
                    ),
                    {"name": name, "desc": str(b.get("description") or "")[:500], "credits": credits, "price": price_paise},
                )
            ).scalar_one()
            action = "package.created"
            extra = {"id": created_id}
        elif resource == "announcements":
            content = str(b.get("content") or "").strip()
            audience = str(b.get("audience") or "all")
            if len(name) < 3 or len(name) > 200 or not content or len(content) > 5000 or audience not in ("all", "developers", "billing"):
                raise AppError("Invalid announcement", 400)
            created_id = (
                await db.execute(
                    text(
                        f"""
                        INSERT INTO {SCHEMA}.vachaspati_announcements (title, content, audience, created_by)
                        VALUES (:t, :c, :a, :cb) RETURNING id::text
                        """
                    ),
                    {"t": name, "c": content, "a": audience, "cb": admin.user_id},
                )
            ).scalar_one()
            action = "announcement.created"
            extra = {"id": created_id}
        elif resource == "incidents":
            severity = str(b.get("severity") or "")
            pub_vis = b.get("public_visible") if isinstance(b.get("public_visible"), bool) else True
            if not name or len(name) > 200 or severity not in ("low", "medium", "high", "critical"):
                raise AppError("Invalid incident", 400)
            created_id = (
                await db.execute(
                    text(
                        f"""
                        INSERT INTO {SCHEMA}.vachaspati_service_incidents (title, details, severity, public_visible, created_by)
                        VALUES (:t, :d, :s, :pv, :cb) RETURNING id::text
                        """
                    ),
                    {"t": name, "d": str(b.get("details") or "")[:3000], "s": severity, "pv": pub_vis, "cb": admin.user_id},
                )
            ).scalar_one()
            action = "incident.opened"
            extra = {"id": created_id}
        else:  # admins
            uid = str(b.get("user_id") or "")
            role = str(b.get("role") or "")
            if not valid_uuid(uid) or role not in VALID_ADMIN_ROLES:
                raise AppError("Invalid admin role", 400)
            created_id = (
                await db.execute(
                    text(
                        f"""
                        INSERT INTO {SCHEMA}.vachaspati_admin_roles (user_id, role, active, created_by)
                        VALUES (:uid, :role, true, :cb)
                        ON CONFLICT (user_id) DO UPDATE SET role = excluded.role, active = true
                        RETURNING user_id::text
                        """
                    ),
                    {"uid": uid, "role": role, "cb": admin.user_id},
                )
            ).scalar_one()
            action = "admin.granted"
            extra = {"user_id": created_id}

        await write_audit(
            db, admin.user_id, action, resource, created_id,
            redact_mapping({"name": name, "role": b.get("role") if resource == "admins" else None}),
        )
        await db.commit()
        return JSONResponse({"ok": True, **extra}, status_code=201)
    except IntegrityError:
        await db.rollback()
        raise ConflictError("Record already exists") from None


@router.patch("/{resource}/{resource_id}", dependencies=[Depends(require_safe_origin)])
async def admin_update_resource(
    resource: str, resource_id: str, request: Request, db: AsyncSession = Depends(get_db)
) -> JSONResponse:
    allowed = UPDATE_ACL.get(resource)
    if not allowed:
        raise NotFoundError("Not found")
    admin = await require_admin_roles(request, db, allowed)
    b = await request.json()
    if not isinstance(b, dict):
        raise AppError("Invalid request", 400)

    updated_count = 0
    action = ""

    if resource == "users":
        if not valid_uuid(resource_id) or not isinstance(b.get("disabled"), bool):
            raise AppError("User ID and disabled boolean required", 400)
        if resource_id == admin.user_id and b["disabled"]:
            raise ForbiddenError("Cannot disable own admin account")
        res = await db.execute(
            text(
                f"""
                UPDATE {SCHEMA}.vachaspati_users
                SET disabled_at = CASE WHEN :dis THEN now() ELSE NULL END, updated_at = now()
                WHERE id = :id RETURNING id
                """
            ),
            {"id": resource_id, "dis": b["disabled"]},
        )
        updated_count = 1 if res.first() else 0
        action = "user.disabled" if b["disabled"] else "user.enabled"
        if b["disabled"] and updated_count:
            await db.execute(
                text(f"UPDATE {SCHEMA}.vachaspati_sessions SET revoked_at = now() WHERE user_id = :id AND revoked_at IS NULL"),
                {"id": resource_id},
            )
            await db.execute(
                text(f"UPDATE {SCHEMA}.vachaspati_admin_sessions SET revoked_at = now() WHERE user_id = :id AND revoked_at IS NULL"),
                {"id": resource_id},
            )
    elif resource == "admins":
        if not valid_uuid(resource_id) or not isinstance(b.get("active"), bool):
            raise AppError("Invalid admin update", 400)
        role = b.get("role") if isinstance(b.get("role"), str) else None
        if role is not None and role not in VALID_ADMIN_ROLES:
            raise AppError("Invalid admin update", 400)
        if resource_id == admin.user_id and (not b["active"] or (role and role != "superadmin")):
            raise ForbiddenError("Cannot remove your own superadmin access")
        await db.execute(text("SELECT pg_advisory_xact_lock(29385701)"))
        if not b["active"] or (role and role != "superadmin"):
            own = (
                await db.execute(
                    text(f"SELECT role FROM {SCHEMA}.vachaspati_admin_roles WHERE user_id = :id"),
                    {"id": resource_id},
                )
            ).first()
            if own and own[0] == "superadmin":
                left = int(
                    (
                        await db.execute(
                            text(f"SELECT count(*) FROM {SCHEMA}.vachaspati_admin_roles WHERE role = 'superadmin' AND active = true")
                        )
                    ).scalar_one()
                )
                if left <= 1:
                    raise ConflictError("Cannot remove the last superadmin")
        res = await db.execute(
            text(
                f"""
                UPDATE {SCHEMA}.vachaspati_admin_roles
                SET active = :active, role = COALESCE(:role, role)
                WHERE user_id = :id RETURNING user_id
                """
            ),
            {"id": resource_id, "active": b["active"], "role": role},
        )
        updated_count = 1 if res.first() else 0
        action = "admin.updated"
        if updated_count:
            await db.execute(
                text(f"UPDATE {SCHEMA}.vachaspati_admin_sessions SET revoked_at = now() WHERE user_id = :id AND revoked_at IS NULL"),
                {"id": resource_id},
            )
    elif resource == "agents":
        status = str(b.get("status") or "")
        if not valid_uuid(resource_id) or status not in ("draft", "active", "paused"):
            raise AppError("Invalid agent status", 400)
        if status == "active":
            if not await get_platform_flag(db, "agent_publishing_enabled", True):
                raise ForbiddenError("Publishing is disabled")
            a = (
                await db.execute(
                    text(f"SELECT llm_model, interaction_mode FROM {SCHEMA}.vachaspati_agents WHERE id = :id"),
                    {"id": resource_id},
                )
            ).mappings().first()
            settings = get_settings()
            if not a or not a["llm_model"] or not settings.openrouter_api_key:
                raise ConflictError("OpenRouter model and credentials are required")
            dcount = int(
                (
                    await db.execute(
                        text(f"SELECT count(*) FROM {SCHEMA}.vachaspati_agent_domains WHERE agent_id = :id"),
                        {"id": resource_id},
                    )
                ).scalar_one()
            )
            if dcount < 1:
                raise ConflictError("Add at least one approved domain")
            if "voice" in a["interaction_mode"] and not (settings.voice_ready or settings.livekit_configured):
                raise ConflictError("Voice worker must be configured for voice agents")
        res = await db.execute(
            text(f"UPDATE {SCHEMA}.vachaspati_agents SET status = :st, updated_at = now() WHERE id = :id RETURNING id"),
            {"id": resource_id, "st": status},
        )
        updated_count = 1 if res.first() else 0
        action = "agent.status.updated"
    elif resource == "models":
        if not _MODEL_SLUG_RE.match(resource_id) or not isinstance(b.get("enabled"), bool):
            raise AppError("Invalid model status", 400)
        if b["enabled"] is True:
            m = (
                await db.execute(
                    text(f"SELECT capability FROM {SCHEMA}.vachaspati_voice_models WHERE id = :id"),
                    {"id": resource_id},
                )
            ).first()
            if not m:
                raise NotFoundError("Model not found")
            settings = get_settings()
            if m[0] == "agent":
                if not settings.openrouter_api_key:
                    raise ConflictError("OpenRouter is not configured")
            else:
                if not settings.voice_ready:
                    raise ConflictError("Speech inference worker is not configured")
                checks = await actual_service_health()
                if not any(c["service"] == "voice_engine" and c["status"] == "healthy" for c in checks):
                    raise ConflictError("Speech inference worker health check failed")
        res = await db.execute(
            text(f"UPDATE {SCHEMA}.vachaspati_voice_models SET enabled = :en WHERE id = :id RETURNING id"),
            {"id": resource_id, "en": b["enabled"]},
        )
        updated_count = 1 if res.first() else 0
        action = "model.status.updated"
    elif resource == "plans":
        if not valid_uuid(resource_id):
            raise AppError("Invalid plan", 400)
        allowed_fields = ("name", "monthly_credits", "daily_limit", "weekly_limit", "monthly_limit", "concurrency_limit", "enabled")
        params: dict[str, Any] = {"id": resource_id}
        set_clauses: list[str] = []
        for k, v in b.items():
            if k not in allowed_fields:
                raise AppError("Unsupported plan field", 400)
            if k == "enabled":
                if not isinstance(v, bool):
                    raise AppError("Invalid plan field", 400)
            elif k == "name":
                if not isinstance(v, str) or not v.strip() or len(v) > 120:
                    raise AppError("Invalid plan field", 400)
            else:
                if not isinstance(v, int) or isinstance(v, bool) or v < (1 if k == "concurrency_limit" else 0):
                    raise AppError("Invalid plan field", 400)
            params[k] = v
            set_clauses.append(f"{k} = :{k}")
        if not set_clauses:
            raise AppError("No changes", 400)
        res = await db.execute(
            text(f"UPDATE {SCHEMA}.vachaspati_plans SET {', '.join(set_clauses)} WHERE id = :id RETURNING id"),
            params,
        )
        updated_count = 1 if res.first() else 0
        action = "plan.updated"
    elif resource == "rates":
        if resource_id not in ("agent", "stt", "tts"):
            raise AppError("Invalid capability", 400)
        u_sz, cpu, en = b.get("unit_size"), b.get("credits_per_unit"), b.get("enabled")
        if (
            not isinstance(u_sz, int) or isinstance(u_sz, bool) or u_sz < 1
            or not isinstance(cpu, int) or isinstance(cpu, bool) or cpu < 1
            or not isinstance(en, bool)
        ):
            raise AppError("Invalid rate", 400)
        res = await db.execute(
            text(
                f"""
                UPDATE {SCHEMA}.vachaspati_rates
                SET unit_size = :u, credits_per_unit = :c, enabled = :e, updated_at = now()
                WHERE capability = :cap RETURNING id
                """
            ),
            {"cap": resource_id, "u": u_sz, "c": cpu, "e": en},
        )
        updated_count = 1 if res.first() else 0
        action = "rate.updated"
    elif resource == "packages":
        if not valid_uuid(resource_id) or not isinstance(b.get("enabled"), bool):
            raise AppError("Invalid package", 400)
        res = await db.execute(
            text(f"UPDATE {SCHEMA}.vachaspati_credit_packages SET enabled = :en WHERE id = :id RETURNING id"),
            {"id": resource_id, "en": b["enabled"]},
        )
        updated_count = 1 if res.first() else 0
        action = "package.status.updated"
    elif resource == "settings":
        allowed_keys = {
            "signup_enabled",
            "agent_publishing_enabled",
            "maintenance_mode",
            "email_verification_required",
            "openrouter_free_fallbacks_enabled",
        }
        if resource_id not in allowed_keys or not isinstance(b.get("value"), bool):
            raise AppError("Unsupported platform setting", 400)
        if resource_id == "maintenance_mode" and admin.role != "superadmin":
            raise ForbiddenError("Only superadmin may change maintenance mode")
        if resource_id == "email_verification_required" and b["value"] is True and not get_settings().email_configured:
            raise ConflictError("Verify the email provider configuration before requiring account verification")
        res = await db.execute(
            text(
                f"""
                UPDATE {SCHEMA}.vachaspati_platform_settings
                SET value = CAST(:val AS jsonb), updated_by = :ub, updated_at = now()
                WHERE key = :k RETURNING key
                """
            ),
            {"k": resource_id, "val": json.dumps(b["value"]), "ub": admin.user_id},
        )
        updated_count = 1 if res.first() else 0
        action = "setting.updated"
        if resource_id == "openrouter_free_fallbacks_enabled":
            await clear_fallback_caches()
    elif resource == "announcements":
        if not valid_uuid(resource_id) or not isinstance(b.get("published"), bool):
            raise AppError("Invalid announcement", 400)
        res = await db.execute(
            text(f"UPDATE {SCHEMA}.vachaspati_announcements SET published = :p, updated_at = now() WHERE id = :id RETURNING id"),
            {"id": resource_id, "p": b["published"]},
        )
        updated_count = 1 if res.first() else 0
        action = "announcement.updated"
    elif resource == "tickets":
        st = str(b.get("status") or "")
        if not valid_uuid(resource_id) or st not in ("open", "in_progress", "waiting_customer", "resolved", "closed"):
            raise AppError("Invalid ticket status", 400)
        res = await db.execute(
            text(
                f"""
                UPDATE {SCHEMA}.vachaspati_support_tickets
                SET status = :st, updated_at = now(),
                    resolved_at = CASE WHEN :st IN ('resolved', 'closed') THEN now() ELSE NULL END
                WHERE id = :id RETURNING id
                """
            ),
            {"id": resource_id, "st": st},
        )
        updated_count = 1 if res.first() else 0
        action = "ticket.status.updated"
    elif resource == "incidents":
        st = str(b.get("status") or "")
        if not valid_uuid(resource_id) or st not in ("investigating", "identified", "monitoring", "resolved"):
            raise AppError("Invalid incident status", 400)
        res = await db.execute(
            text(
                f"""
                UPDATE {SCHEMA}.vachaspati_service_incidents
                SET status = :st, resolved_at = CASE WHEN :st = 'resolved' THEN now() ELSE NULL END
                WHERE id = :id RETURNING id
                """
            ),
            {"id": resource_id, "st": st},
        )
        updated_count = 1 if res.first() else 0
        action = "incident.updated"
    elif resource == "api_keys":
        if not valid_uuid(resource_id) or b.get("revoke") is not True:
            raise AppError("Invalid revocation", 400)
        res = await db.execute(
            text(f"UPDATE {SCHEMA}.vachaspati_api_keys SET revoked_at = now() WHERE id = :id AND revoked_at IS NULL RETURNING id"),
            {"id": resource_id},
        )
        updated_count = 1 if res.first() else 0
        action = "key.revoked"
    elif resource == "accounts":
        if not valid_uuid(resource_id):
            raise AppError("Invalid account ID", 400)
        if isinstance(b.get("plan_id"), str) and valid_uuid(b["plan_id"]):
            res = await db.execute(
                text(f"UPDATE {SCHEMA}.vachaspati_accounts SET plan_id = :pid WHERE id = :id RETURNING id"),
                {"id": resource_id, "pid": b["plan_id"]},
            )
            updated_count = 1 if res.first() else 0
            action = "account.plan.changed"
        elif (
            isinstance(b.get("wallet_adjustment"), int)
            and not isinstance(b.get("wallet_adjustment"), bool)
            and b["wallet_adjustment"] != 0
            and abs(b["wallet_adjustment"]) <= 1_000_000
        ):
            reason = str(b.get("reason") or "").strip()
            if len(reason) < 10 or len(reason) > 300:
                raise AppError("Supply a 10–300 character credit adjustment reason", 400)
            acc = (
                await db.execute(
                    text(f"SELECT wallet_credits FROM {SCHEMA}.vachaspati_accounts WHERE id = :id FOR UPDATE"),
                    {"id": resource_id},
                )
            ).first()
            if not acc:
                raise NotFoundError("Account not found")
            if int(acc[0]) + int(b["wallet_adjustment"]) < 0:
                raise ConflictError("Cannot make prepaid balance negative")
            await db.execute(
                text(f"UPDATE {SCHEMA}.vachaspati_accounts SET wallet_credits = wallet_credits + :delta WHERE id = :id"),
                {"id": resource_id, "delta": int(b["wallet_adjustment"])},
            )
            await db.execute(
                text(
                    f"""
                    INSERT INTO {SCHEMA}.vachaspati_credit_ledger (account_id, delta, wallet_delta, reason, request_id)
                    VALUES (:id, :delta, :delta, :reason, :rid)
                    """
                ),
                {
                    "id": resource_id,
                    "delta": int(b["wallet_adjustment"]),
                    "reason": f"admin_adjustment:{reason}",
                    "rid": f"admin:{uuid.uuid4()}",
                },
            )
            updated_count = 1
            action = "account.wallet.adjusted"
        else:
            raise AppError("Specify plan_id or wallet_adjustment", 400)

    if updated_count == 0:
        await db.rollback()
        raise NotFoundError("Record not found")

    # SEC-04 FIX: redact sensitive fields before writing audit log details.
    await write_audit(db, admin.user_id, action, resource, resource_id, redact_mapping(b))
    await db.commit()
    return JSONResponse({"ok": True})
