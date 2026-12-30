# Vāchaspati AI — Super Admin and Production Operations

The platform uses **custom email/password authentication** backed directly by PostgreSQL (hosted on Supabase or any PostgreSQL 16 server) through the authoritative **FastAPI control plane** (`backend/`). Supabase Auth is **not** used. Every application table lives in the private `vachaspati_private` schema and begins with `vachaspati_`.

The separate administrative control plane is served at **`/superadmin`** by the Next.js frontend (`frontend/`), proxying through `/api/*` to FastAPI with its own HttpOnly cookie (`vachaspati_admin_session`), independent administrator roles, and time-based authenticator-code MFA. Public registration never grants administrative privileges.

## First-time superadmin bootstrap (no hardcoded administrator)

1. Configure `DATABASE_URL`, `DATABASE_STATEMENT_CACHE_SIZE=0` (for Supabase transaction pooler port `6543`), `APP_ORIGIN`, `ADMIN_MFA_ENCRYPTION_KEY`, and `INTERNAL_SERVICE_TOKEN` on the FastAPI backend. Generate keys with `openssl rand -hex 32`.
2. Configure `BACKEND_INTERNAL_URL` on the Next.js frontend (`frontend/`).
3. Sign up with your email at `/signup` (and confirm email if `email_verification_required` is enabled).
4. From your PostgreSQL SQL editor, grant the initial `superadmin` role strictly to that existing account:

```sql
INSERT INTO vachaspati_private.vachaspati_admin_roles (user_id, role)
SELECT id, 'superadmin'
FROM vachaspati_private.vachaspati_users
WHERE email = lower('REPLACE_WITH_YOUR_REGISTERED_EMAIL')
ON CONFLICT (user_id) DO UPDATE
SET role = excluded.role, active = true;
```

5. Sign in normally, open `/superadmin/setup`, confirm your password, and enroll your TOTP authenticator secret. Verify a fresh 6-digit code.
6. Subsequent privileged logins use `/superadmin/login` (email + password + 6-digit TOTP). Sessions expire after 4 hours and can be revoked immediately. Login throttling uses composite `email:ip` keys to prevent remote email-only lockout DoS.

## Administrator roles

- `superadmin`: full access, role assignment, maintenance mode, model publishing, security, customer and wallet changes.
- `operations`: agent/model operations, incidents, service health, support, API key revocation, announcements, selected settings.
- `support`: account inspection, user suspension, ticket triage, incidents, limited API key metadata.
- `finance`: plans, credit rates, prepaid packages, payment orders, usage, audited wallet adjustments, reservation reconciliation.
- `analyst`: read-only overview, usage, audit, cost model, and service health.

Every privileged mutation writes to `vachaspati_admin_audit` with automatic redaction of passwords, tokens, keys, secrets, and MFA payloads.

## Admin API & Operational Modules (FastAPI)

| Module | Endpoint | Purpose |
|---|---|---|
| Overview | `GET /api/admin/overview` | Live counts, active voice sessions, expired reservations, integration flags |
| Users | `GET /api/admin/users`, `PATCH /api/admin/users/:id` | Inspect accounts, suspend/reactivate, revoke sessions |
| Staff access | `GET/POST /api/admin/admins`, `PATCH /api/admin/admins/:id` | Manage roles (last superadmin protected) |
| Workspaces | `GET /api/admin/accounts`, `PATCH /api/admin/accounts/:id` | Switch plans, audited wallet adjustments |
| Agents | `GET /api/admin/agents`, `PATCH /api/admin/agents/:id` | Inspect, pause, publish |
| Voice models | `GET/POST /api/admin/models`, `PATCH /api/admin/models/:id` | Manage model catalog (enforces worker health check) |
| Plans & rates | `GET/POST/PATCH /api/admin/plans`, `/rates` | Allowances, quotas, concurrency limits, metering |
| Prepaid packages & payments | `/api/admin/packages`, `/api/admin/payments` | INR credit packages & captured Razorpay history |
| Reservations | `GET/POST /api/admin/reservations` | Inspect & reconcile expired credit reservations |
| Voice sessions | `GET /api/admin/voice-sessions` | Active LiveKit rooms, latency metrics, end reasons |
| Cost model | `GET /api/admin/costs` | Configurable internal unit costs per capability |
| Free AI fallbacks | `GET/POST/PATCH /api/admin/openrouter-fallbacks` | Refresh live zero-priced OpenRouter catalog, ordering, enable/disable |
| Incidents | `GET/POST/PATCH /api/admin/incidents` | Public outages vs internal-only (`public_visible=false`) incidents |
| Announcements | `GET/POST/PATCH /api/admin/announcements` | Customer-facing platform notices |
| Support | `GET /api/admin/tickets`, `GET/POST /api/admin/support/:id` | Threaded replies & private staff notes |
| Service health | `GET /api/admin/health` | Live probes for PostgreSQL, Redis, OpenRouter, Voice Engine, LiveKit, Razorpay, Resend |
| Audit log | `GET /api/admin/audit` | Redacted immutable administrative trail |

## Prepaid billing (Razorpay)

1. Configure `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`, and `RAZORPAY_WEBHOOK_SECRET` on FastAPI.
2. Register webhook URL `https://YOUR_DOMAIN/api/billing/webhook` for `payment.captured`, `payment.failed`, and `refund.*`.
3. Only the raw-body HMAC-SHA256 verified `payment.captured` webhook credits prepaid wallets, with exact-once deduplication via `x-razorpay-event-id`.
4. Refund webhooks create **internal-only** (`public_visible = false`) `Razorpay refund review` incidents — they are never leaked to customer notification bells.

## Database migrations & rollback

- Historical baseline: `supabase/migrations/` (8 SQL files, 35 tables).
- Ongoing evolution: Alembic (`backend/alembic.ini`), revision `0001_baseline` + strictly additive `0002_platform_extensions` (45 tables total including `alembic_version`).
- Back up with `pg_dump --schema=vachaspati_private` before staging/production upgrades.
- Integrity check: `python scripts/verify_db_integrity.py`.

## OpenRouter free-model failover

Vāchaspati uses OpenRouter's ordered `models` routing with the agent's selected model first and verified zero-priced text-in/text-out free models appended in administrator priority order (`openrouter/free` pinned last). Paid, non-text, dynamic-priced, and repriced models are rejected automatically. On catalog errors, the platform fails closed to the agent's selected primary model.
