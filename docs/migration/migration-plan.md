# Migration Plan — Next.js API Routes to FastAPI + LiveKit Voice Engine

## 1. Guiding Principles
1. **Zero data loss:** Preserve `vachaspati_private` schema and all 35 existing tables; additive migrations only.
2. **Contract compatibility:** Every existing `/api/*` endpoint preserves path, method, auth semantics, and JSON shape unless fixing a verified bug/security defect.
3. **One authoritative implementation:** Business logic lives exclusively in `backend/` (control plane) and `voice-engine/` (real-time media). Next.js uses a thin proxy for same-origin cookies and widget compatibility.
4. **Incremental verification:** Each phase ships with unit, integration, and parity tests before moving on.
5. **Safe fallback/rollback:** Legacy SQL files in `supabase/migrations/` remain untouched; legacy `worker/` stays clearly marked until `voice-engine/` passes verification.

## 2. Phases

| Phase | Scope | Exit Criteria |
|---|---|---|
| **0. Baseline** | Audit repo, record git commit (`df8b97e`), run existing tests, create migration branch `feat/fastapi-livekit-architecture`, author audit/architecture/threat-model docs. | Complete (6 docs created, 8/8 baseline tests green). |
| **1. FastAPI Core** | Scaffold `backend/` (`pyproject.toml`, Pydantic settings, async SQLAlchemy 2.0 + `asyncpg`, structlog + correlation IDs, redaction, exception handlers, Redis client, Alembic baseline + additive migration). | Health endpoints + Alembic upgrade/downgrade pass on real PostgreSQL 16. |
| **2. Core Control Plane** | Migrate auth (`scrypt-v1` compatible), sessions, CSRF, email verify, password reset, superadmin TOTP MFA + 5 roles + audit log, multi-tenant workspaces, agents CRUD + domains, API keys, support tickets, notifications (with SEC-01 fix), announcements, catalog, health, OpenRouter fallback registry. | Parity tests pass against real Postgres; cross-tenant & RBAC tests pass. |
| **3. Financial & Billing** | Migrate credit balance, atomic reservations with reservation state table + reconciliation (fixing BUG-01 & BUG-02), quotas, concurrency slots, Razorpay order creation + raw-body HMAC webhook + duplicate/refund handling. | High-concurrency reservation tests (zero negative balances, zero double-charges), webhook replay tests pass. |
| **4. Voice Engine** | Build `voice-engine/` with Pipecat orchestration, LiveKit WebRTC transport, provider registry & adapters (Silero VAD, Sherpa-ONNX, Faster-Whisper, Kokoro, OpenRouter streaming), interruption/barge-in handling, bounded queues, REST `/transcribe` & `/synthesize` parity. | Deterministic audio fixture pipeline tests, barge-in cancellation, timeout & cleanup tests pass. |
| **5. Frontend & Widget** | Move Next.js app to `frontend/` via `git mv` preserving history, replace business API routes with thin proxy `app/api/[...path]/route.ts`, add typed API client (`frontend/lib/api-client.ts`), add `/docs` page, upgrade `public/widget.js` & `agent-test-panel.tsx` for real-time WebRTC voice + live transcripts + barge-in + fallback to turn-based HTTP. | `tsc --noEmit`, Vitest unit tests, `next build`, widget syntax check pass. |
| **6. Agent Intelligence** | Modular knowledge base (document ingestion, chunking, pluggable embeddings, pgvector-ready + full-text fallback retrieval, tenant isolation, prompt-injection boundaries) and controlled agent tools (schemas, scopes, SSRF protection, timeouts, audit logs, human confirmation gate). | Retrieval isolation, injection boundary, and SSRF tests pass. |
| **7. Infrastructure** | Celery worker app, `docker-compose.yml` (frontend, backend, voice-engine, celery-worker, celery-beat, livekit, redis, postgres, nginx, prometheus, grafana), Dockerfiles, Prometheus metrics, Grafana dashboard JSON, OTel tracing, GitHub Actions CI. | Configs valid, Dockerfiles built cleanly, CI covers lint/type/unit/integration/security/E2E. |
| **8. Verification** | Run real PostgreSQL integration suite, HTTPX API suite, security suite, Playwright E2E suite (or document exact sandbox blockers), voice pipeline tests, Locust load benchmark, cost model verification. | Honest test report with exact counts, timings, and verified/blocked matrix. |
| **9. Finalization** | Complete all required docs (`README.md`, deployment guides, runbooks, cost model, developer guide, test strategy/results, performance report, production readiness, `CHANGELOG.md`), clean git commits. | All independently achievable acceptance criteria met; blockers explicitly disclosed. |

## 3. Rollback Strategy
- Revert traffic at Nginx / Vercel to the previous Next.js commit (`df8b97e`).
- Because all Alembic schema changes after the baseline are **strictly additive** (new tables + nullable/defaulted columns), the legacy Next.js app can continue operating against the same database with zero downtime if rollback is required.
