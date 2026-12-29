# Current State Architecture Audit — Vāchaspati AI (`sonora-voice`)

**Audit Date:** 2026-12-29  
**Baseline Commit:** `df8b97e` (`main`)  
**Migration Branch:** `feat/fastapi-livekit-architecture`

---

## 1. Repository Baseline

| Attribute | Actual Finding |
|---|---|
| Framework | Next.js `^15.5.0` App Router + React `^19.1.0` + TypeScript `^5.8.0` |
| Styling | Tailwind CSS `^4.3.5`, `shadcn` `^4.23.1`, `radix-ui` `^1.8.1`, `motion` `^12.23.24` |
| Database driver | `pg` `8.23.1` connected to Supabase-hosted PostgreSQL (`vachaspati_private` schema) |
| Custom Auth | Email/password with Node `crypto.scrypt` (`N=32768, r=8, p=1, dkLen=64`), SHA-256 hashed session tokens in HttpOnly cookies (`vachaspati_session`) |
| Admin Auth | Separate `/superadmin` cookie (`vachaspati_admin_session`), AES-256-GCM encrypted TOTP secrets, SHA-1 6-digit TOTP with `last_counter` replay protection |
| Inference | OpenRouter REST chat completions (`stream: false`) + separate Node.js `worker/server.mjs` (`sherpa-onnx-node` `^1.13.8`) |
| Payments & Email | Razorpay REST Orders API + HMAC-SHA256 webhook; Resend REST API |
| Migrations | 8 SQL files under `supabase/migrations/`, defining **35 tables** in `vachaspati_private` (all with RLS enabled and `anon`/`authenticated` revoked) |
| Existing Tests | `tests/openrouter-fallbacks.test.mjs` — **8 / 8 passing** via `node --experimental-strip-types --test` |
| Syntax Checks | `node --check public/widget.js` and `node --check worker/server.mjs` — **passing** |
| Missing Baseline Tooling | `node_modules` not preinstalled in fresh VM; no `tsc` build in baseline check before install; no pytest/vitest/playwright/load tests |
| GitHub Actions | Single `.github/workflows/ci.yml` running fallback tests, `tsc --noEmit`, `next build`, and syntax checks |

---

## 2. Frontend Page Inventory (15 pages)

- Public: `/` (`app/page.tsx`)
- Auth: `/login`, `/signup`, `/forgot-password`, `/reset-password`, `/verify-email`
- Dashboard: `/dashboard`, `/dashboard/billing`, `/dashboard/keys`, `/dashboard/notifications`, `/dashboard/support`, `/dashboard/usage`
- Super Admin: `/superadmin`, `/superadmin/login`, `/superadmin/setup`
- **Gap identified:** `README.md` references `/docs` for API documentation, but no `app/docs/page.tsx` exists in the repository.

---

## 3. Existing Defects, Security Issues & Bottlenecks Identified by Inspection

| ID | Severity | File & Line | Actual Finding |
|---|---|---|---|
| **BUG-01** | **High** | `lib/server/credits.ts:116` | In `finishUsage()` failure path, `statusCode` and `0` are **swapped**: `credits` column receives `statusCode` (e.g., `503`) and `status_code` column receives `0`, corrupting usage telemetry and credit-spent analytics on failed requests. |
| **BUG-02** | **High** | `app/api/console/agents/[id]/test/route.ts:69,135` | Console test route divides billable units by `10` (STT) and `100` (TTS) **before** calling `reserveCredits()`, which divides by `unit_size` (`10` / `100`) a second time — undercharging console test STT by ~10x and TTS by ~100x relative to `/api/v1/*`. |
| **SEC-01** | **High** | `app/api/console/notifications/route.ts:64,83,130` | Customer notifications query selects **all** rows from `vachaspati_service_incidents` without filtering visibility. Razorpay `refund.*` webhooks (`app/api/billing/webhook/route.ts:44`) insert internal `"Razorpay refund review"` incidents containing webhook `event_id` and `type` directly into that table, leaking internal financial incidents to every logged-in customer. |
| **SEC-02** | **Medium** | `app/api/admin/auth/[action]/route.ts:55` | Admin login rate-limit key is `admin-login:${email}` only (no client IP). An attacker who knows an admin email can lock out the administrator for 15 minutes (DoS). |
| **SEC-03** | **Medium** | `app/api/auth/password-reset/[action]/route.ts:18` & `app/api/auth/verify/[action]/route.ts:17` | Rate-limit keys use email only without IP dimension, and `password-reset/request` returns HTTP 503 only on mail failure (minor timing/oracle signal). |
| **SEC-04** | **Medium** | `app/api/admin/[resource]/[id]/route.ts:139` | Full raw request body `JSON.stringify(b)` is persisted to `vachaspati_admin_audit.details` without redaction/allowlisting. |
| **SEC-05** | **Medium** | `app/api/console/agents/[id]/test/route.ts:43` | Allows `viewer` role to invoke billable LLM/STT/TTS calls against the workspace wallet. |
| **SEC-06** | **Medium** | `app/api/v1/agents/[id]/chat/route.ts:25` | On exception, reflects raw `req.headers.get('origin')` in `Access-Control-Allow-Origin` even if origin validation failed before `agentChat`. |
| **SEC-07** | **Low** | `lib/server/platform.ts:11` | `safeOrigin()` trusts raw `x-forwarded-host` / `host` headers without strict proxy validation; acceptable behind a trusted reverse proxy but fragile when exposed directly. |
| **SEC-08** | **Low** | `lib/server/db.ts` & `app/api/console/agents/[id]/route.ts:62` | When `DELETE` or `UPDATE` runs on `vachaspati_api_usage` / `vachaspati_conversations`, there is no background cleanup job for expired `vachaspati_concurrency_slots`, `vachaspati_request_limits`, or `vachaspati_login_attempts`. |
| **SEC-09** | **Medium** | `lib/server/openrouter.ts:52` & `lib/server/openrouter-fallbacks.ts:54` | OpenRouter calls are non-streaming (`stream: false`), with up to 45s timeout and no circuit breaker. Long-running LLM/STT/TTS requests execute inside Next.js serverless functions, creating timeout and cost-exposure risks. |
| **ARCH-01** | **High** | `public/widget.js` & `worker/server.mjs` | Voice is strictly sequential turn-based HTTP: record full clip → decode & resample to WAV in browser → POST `/transcribe` → POST `/chat` → POST `/speak` → play blob. No WebRTC, no Silero VAD, no barge-in/interruption, no partial transcripts, no streaming TTS. |
| **ARCH-02** | **Medium** | `app/api/**` | Business logic is duplicated/spread across Next.js route handlers and `lib/server/*`, tightly coupling frontend hosting (Vercel) to backend DB pooling and inference networking. |
| **ARCH-03** | **Low** | `app/api/billing/webhook/route.ts:44` | Refund events open an incident for manual reconciliation; there is no automatic refund ledger adjustment policy or reconciliation task. |
| **ARCH-04** | **Low** | `lib/server/agent-runtime.ts:55` | Module-level mutable `hasProviderModelCol` flag checks column existence lazily on catch instead of enforcing schema version via migrations. |
| **ARCH-05** | **Low** | `lib/server/credentials.ts:50` & `lib/server/openrouter-fallbacks.ts:30` | In-memory caches (`fallbackCache`, `prefsCache`) are per-process and won't stay coherent across multiple replicas without Redis pub/sub or short TTL coordination. |
| **DATA-01** | **Medium** | `supabase/migrations/202611230001_core_platform.sql:127` | `vachaspati_api_usage` has `model_id` FK referencing `vachaspati_voice_models(id)`, so OpenRouter model IDs cannot be stored there directly (which is why migration `202611260001` added `provider_model_id` text). |
| **DATA-02** | **Low** | `supabase/migrations/202611230002_billing_and_agent_runtime.sql` | No `vachaspati_knowledge_*`, `vachaspati_voice_sessions`, or `vachaspati_agent_tools` tables exist yet for RAG, real-time voice metering, or controlled tool calls. |
| **DATA-03** | **Low** | `lib/server/credits.ts:107` | No `status='reserved'` vs `status='settled'` state machine on credit reservations; reservations immediately insert a negative debit row and rely on `finishUsage` inserting a compensating `refund` row, with no reconciliation job for crashed workers. |

---

## 4. Existing Preserved Capabilities

All of the following must be preserved 100% through migration:
1. Custom email/password auth with `scrypt-v1` hash compatibility, login throttling, password reset, optional email verification.
2. Separate MFA-protected Super Admin console (`/superadmin`) with 5 RBAC roles (`superadmin`, `operations`, `support`, `finance`, `analyst`), TOTP replay protection, AES-256-GCM secret encryption, audit log.
3. Multi-tenant accounts & memberships (`owner`, `admin`, `developer`, `viewer`).
4. Agent CRUD, emoji avatar, instructions, greeting, accent color, interaction mode (`voice-text`, `voice`, `text`), approved domains, OpenRouter model selection.
5. Scoped developer API keys (`vch_...`, SHA-256 hashed, prefix, scopes: `agents:read`, `agents:write`, `audio:write`, `usage:read`).
6. OpenRouter dynamic zero-priced text-in/text-out free fallback registry, admin ordering/enablement, `openrouter/free` pinned last, fail-closed catalog validation, `<think>` stripping, alternating user-first history normalization, system prompt hardening.
7. Atomic credit reservations (monthly plan credits first, prepaid `wallet_credits` second), daily/weekly/monthly quotas, concurrency slots, failure refunds.
8. Razorpay INR prepaid credit orders and raw-body HMAC-SHA256 webhook fulfillment with event ID deduplication.
9. Support tickets with threaded replies, internal staff notes, and rate limiting.
10. Customer notifications with per-user read state (fixed to exclude internal-only incidents).
11. Public catalog, public announcements, and service health probes.
12. Embeddable Shadow DOM widget (`public/widget.js`) preserving script-tag API (`data-agent-id`).
