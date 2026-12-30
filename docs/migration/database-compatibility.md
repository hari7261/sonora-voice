# Database Compatibility & Migration Strategy — Vāchaspati AI

## 1. Verified Baseline Schema (`vachaspati_private`)

All **35 tables** across 8 SQL migrations in `supabase/migrations/` are preserved intact:

| Migration File | Tables Created | Alterations / Seeds |
|---|---|---|
| `202611230001_core_platform.sql` | `vachaspati_users`, `vachaspati_sessions`, `vachaspati_login_attempts`, `vachaspati_password_resets`, `vachaspati_voice_models`, `vachaspati_model_languages`, `vachaspati_plans`, `vachaspati_accounts`, `vachaspati_account_members`, `vachaspati_agents`, `vachaspati_agent_domains`, `vachaspati_api_keys`, `vachaspati_conversations`, `vachaspati_messages`, `vachaspati_credit_ledger`, `vachaspati_api_usage` (16) | Enables `pgcrypto`, creates `vachaspati_private`, revokes `public`/`anon`/`authenticated`, enables RLS |
| `202611230002_billing_and_agent_runtime.sql` | `vachaspati_rates`, `vachaspati_request_limits`, `vachaspati_concurrency_slots` (3) | Adds `llm_model`, `greeting`, `accent_color`, `interaction_mode` to `vachaspati_agents`; seeds `starter` plan and `agent`/`stt`/`tts` rates |
| `202611230003_superadmin_billing.sql` | `vachaspati_admin_roles`, `vachaspati_admin_mfa`, `vachaspati_admin_sessions`, `vachaspati_admin_audit`, `vachaspati_platform_settings`, `vachaspati_credit_packages`, `vachaspati_payment_orders`, `vachaspati_payment_events`, `vachaspati_service_incidents` (9) | Adds `wallet_credits` to accounts, `wallet_delta` to credit ledger; seeds 3 platform settings |
| `202611230004_email_verification.sql` | `vachaspati_email_verifications` (1) | Seeds `email_verification_required` = `false` |
| `202611230005_support_telemetry.sql` | `vachaspati_support_tickets`, `vachaspati_support_messages`, `vachaspati_service_checks`, `vachaspati_announcements` (4) | RLS & revokes |
| `202611260001_openrouter_free_fallbacks.sql` | `vachaspati_openrouter_fallbacks` (1) | Adds `provider_model_id` to `vachaspati_messages` and `vachaspati_api_usage`; seeds 12 free fallback candidates (initially `catalog_available=false`) |
| `202611290001_agent_emoji_logo.sql` | *(0)* | Adds `avatar_emoji` default `'🎙️'` to `vachaspati_agents` |
| `202611290002_notifications_read_state.sql` | `vachaspati_notification_reads` (1) | RLS & revokes |

**Total verified baseline tables:** 35.

## 2. Alembic Baseline & Additive Evolution

- Alembic tracks revisions in `vachaspati_private.alembic_version` (keeps the shared Supabase `public` schema completely untouched).
- **Revision `0001_baseline`:** Idempotently asserts/stamps the existing 35-table Supabase schema (for fresh local/CI databases, applies the original 8 SQL files verbatim via `scripts/bootstrap_db.py` before stamping; on existing staging/production databases, `alembic stamp 0001_baseline` records the baseline with zero DDL).
- **Revision `0002_platform_extensions` (strictly additive):**
  1. Adds `public_visible boolean not null default true` to `vachaspati_service_incidents` (fixes SEC-01; existing `"Razorpay refund review"` rows are marked `false`).
  2. Creates `vachaspati_credit_reservations` (durable reservation lifecycle: `reserved` → `settled` | `released` | `refunded` | `expired`, with idempotency key, estimated vs actual units/credits, `expires_at`, reconciled timestamp).
  3. Creates `vachaspati_voice_sessions` (LiveKit room name, agent, account, conversation, status, worker ID, latency telemetry, duration, settlement ref).
  4. Creates `vachaspati_knowledge_sources`, `vachaspati_knowledge_chunks` (tenant-scoped RAG storage; supports `pgvector` when extension is installed and `tsvector` + lexical fallback everywhere), `vachaspati_agent_knowledge` (many-to-many assignment).
  5. Creates `vachaspati_agent_tools` & `vachaspati_tool_executions` (controlled HTTP/internal tool registry with permission scopes, confirmation flags, SSRF policy, audit trail).
  6. Creates `vachaspati_background_tasks` (durable status tracking for Celery jobs).
  7. Creates `vachaspati_provider_costs` (configurable internal unit costs for LLM, STT, TTS, media transport).
  8. Enables RLS and revokes `anon`, `authenticated` on all new tables.

## 3. Supabase Transaction Pooler Compatibility
- Production `DATABASE_URL` uses Supabase's PgBouncer transaction pooler (port `6543`).
- `asyncpg` is configured with `statement_cache_size=0` and `prepared_statement_cache_size=0` when running against transaction poolers so prepared statements never collide across pooled backends.
- No session-level `SET` tenant variables are relied on to remain set across pooled transactions; tenant predicates (`account_id = :account_id`) are explicitly enforced on every query, and optional `SET LOCAL` is used strictly inside `async with session.begin()`.

## 4. Backup, Dry-Run & Rollback
```bash
# 1. Backup existing database before applying additive migrations
pg_dump --schema=vachaspati_private --format=custom "$DATABASE_URL" > backup_vachaspati_$(date +%Y%m%d_%H%M%S).dump

# 2. Verify SQL generated without mutating DB
alembic upgrade head --sql

# 3. Stamp existing Supabase DB at baseline (if 8 SQL files already applied)
alembic stamp 0001_baseline

# 4. Apply strictly additive extensions
alembic upgrade head

# 5. Verify integrity (row counts, negative balance check, orphan check)
python scripts/verify_db_integrity.py
```
- **Downgrade:** `alembic downgrade 0001_baseline` only drops the newly added tables and column; all 35 original tables and customer records remain untouched. Never run `downgrade` on production without explicit approval and a verified backup.
