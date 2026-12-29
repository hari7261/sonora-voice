"""Verify database schema completeness and financial invariants (read-only)."""

from __future__ import annotations

import asyncio
import os

import asyncpg

SCHEMA = "vachaspati_private"

REQUIRED_TABLES = {
    "vachaspati_users",
    "vachaspati_sessions",
    "vachaspati_accounts",
    "vachaspati_account_members",
    "vachaspati_agents",
    "vachaspati_agent_domains",
    "vachaspati_api_keys",
    "vachaspati_conversations",
    "vachaspati_messages",
    "vachaspati_credit_ledger",
    "vachaspati_api_usage",
    "vachaspati_plans",
    "vachaspati_rates",
    "vachaspati_payment_orders",
    "vachaspati_payment_events",
    "vachaspati_admin_roles",
    "vachaspati_admin_mfa",
    "vachaspati_admin_sessions",
    "vachaspati_admin_audit",
    "vachaspati_platform_settings",
    "vachaspati_support_tickets",
    "vachaspati_support_messages",
    "vachaspati_announcements",
    "vachaspati_service_incidents",
    "vachaspati_openrouter_fallbacks",
    "vachaspati_notification_reads",
    "vachaspati_credit_reservations",
    "vachaspati_voice_sessions",
    "vachaspati_knowledge_sources",
    "vachaspati_knowledge_chunks",
    "vachaspati_agent_tools",
    "vachaspati_background_tasks",
    "vachaspati_provider_costs",
}


async def main() -> None:
    url = os.environ.get("DATABASE_URL", "").replace("postgresql+asyncpg://", "postgresql://")
    if not url:
        raise SystemExit("DATABASE_URL is required")
    conn = await asyncpg.connect(url)
    try:
        rows = await conn.fetch("SELECT tablename FROM pg_tables WHERE schemaname = $1", SCHEMA)
        present = {r["tablename"] for r in rows}
        missing = sorted(REQUIRED_TABLES - present)
        neg_wallets = await conn.fetchval(f"SELECT count(*) FROM {SCHEMA}.vachaspati_accounts WHERE wallet_credits < 0")
        dup_payments = await conn.fetchval(
            f"""
            SELECT count(*) FROM (
              SELECT request_id FROM {SCHEMA}.vachaspati_credit_ledger
              WHERE reason = 'payment_purchase'
              GROUP BY request_id HAVING count(*) > 1
            ) d
            """
        )
        expired_open = await conn.fetchval(
            f"SELECT count(*) FROM {SCHEMA}.vachaspati_credit_reservations WHERE status = 'reserved' AND expires_at < now()"
        )
        public_refunds = await conn.fetchval(
            f"SELECT count(*) FROM {SCHEMA}.vachaspati_service_incidents WHERE title = 'Razorpay refund review' AND public_visible = true"
        )
        print(f"Tables present: {len(present)} | Missing: {missing}")
        print(f"Negative wallets: {neg_wallets} | Duplicate payment credits: {dup_payments}")
        print(f"Expired open reservations: {expired_open} | Leaked refund incidents: {public_refunds}")
        if missing or neg_wallets or dup_payments or public_refunds:
            raise SystemExit(1)
        print("INTEGRITY CHECKS PASSED")
    finally:
        await conn.close()


if __name__ == "__main__":
    asyncio.run(main())
