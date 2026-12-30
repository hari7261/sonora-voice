# Production Readiness Report — Vāchaspati AI v2.0.0-rc.1

**Verdict:** **NOT YET PRODUCTION-READY** — core architecture migration, security remediations, database compatibility, control plane tests, voice orchestrator tests, frontend build, and baseline load benchmarks are **implemented and verified locally**, but live external integrations (Supabase staging, OpenRouter, Razorpay test mode, Resend, LiveKit SFU, and licensed ASR/TTS model weights) remain **unverified due to missing credentials/infrastructure**.

## Status Matrix

| Category | Status | Notes |
|---|---|---|
| Repository audit & architecture docs | **Implemented & verified** | All 6 initial audit/migration/threat docs grounded in actual inspection. |
| FastAPI control plane (`backend/`) | **Implemented & verified** | All 30+ legacy routes migrated + new voice/RAG/tools/ops routes; 0 Ruff errors; 32/32 pytest green. |
| Database schema & Alembic migrations | **Implemented & verified** | All 35 baseline tables preserved; additive `0002_platform_extensions` verified up/down/up on PostgreSQL 16. |
| Security fixes (`BUG-01`, `BUG-02`, `SEC-01`..`SEC-06`, SSRF, RAG fence) | **Implemented & verified** | Proven by targeted integration tests and unit checks. |
| Frontend monorepo move + thin proxy + `/docs` | **Implemented & verified** | Git history preserved via `git mv`; `tsc --noEmit` & `next build` (18 routes) green; 8/8 fallback tests pass. |
| Widget (`frontend/public/widget.js`) | **Implemented & syntax-verified** | Duplicate-init guard, voice state machine, Escape-key close, barge-in stop, media cleanup. |
| Independent Voice Engine (`voice-engine/`) | **Implemented, locally tested** | Bounded queues, VAD, barge-in cancellation, Devanagari splitting, honest 503 when weights absent (5/5 tests pass). |
| Docker Compose, Nginx, Prometheus, Grafana, CI | **Implemented, config-validated** | Validated YAML/JSON configs; Docker Hub pulls blocked by 429 in VM. |
| Load Benchmark (control plane) | **Verified locally** | 1,376 reqs / 15s, 0 failures, p95 = 15 ms (local PG 16 + Redis 7). |
| Backend coverage ≥ 85% target | **Partially met (53%)** | Core security/credits/config 76–100%; expand automated tests for remaining admin/auth error branches & external adapters. |
| Supabase staging migration | **Blocked by credentials** | Needs staging `DATABASE_URL` + least-privilege role. |
| Live OpenRouter / Razorpay sandbox / Resend | **Blocked by credentials** | Needs sandbox/API keys for real integration tests. |
| LiveKit SFU + TURN + licensed ASR/TTS weights | **Blocked by infrastructure** | Needs Linux host (CPU/GPU), TLS/TURN setup, and checksummed licensed weights. |
| Playwright browser E2E against live stack | **Not implemented / blocked** | Run after staging deployment + sandbox credentials are provisioned. |

## Required Go-Live Checklist
1. Supply staging secrets (`.env.example`) and run `scripts/bootstrap_db.py` (fresh) or `alembic stamp 0001_baseline && alembic upgrade head` (existing Supabase).
2. Create a least-privilege PostgreSQL role restricted strictly to `vachaspati_private`.
3. Run Razorpay test-mode payment, duplicate webhook, invalid signature, and refund tests.
4. Mount licensed, checksummed Silero VAD / Faster-Whisper / Sherpa-ONNX / Kokoro weights and verify English + Hindi audio quality and end-of-turn latency.
5. Deploy LiveKit SFU with TLS + TURN/TLS relay and benchmark concurrent WebRTC voice sessions.
6. Execute Playwright E2E suite across signup, MFA superadmin, billing, widget embedding, and cross-tenant rejection.
7. Expand backend pytest coverage from 53% to ≥ 85% on auth/admin/billing/provider error paths.
8. Obtain explicit approval before production deployment and verify `pg_dump` backup & rollback path.
