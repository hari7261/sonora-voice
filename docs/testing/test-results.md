# Test Results — Vāchaspati AI v2.0.0-rc.2

**Date:** 2026-12-30  
**Branch:** `feat/complete-webrtc-coverage-e2e` (merged into `main`)  
**Environment:** Linux VM (Ubuntu 24.04), Python 3.12.16, Node.js v22.23.5, native PostgreSQL 16, native Redis 7

## Summary of Executed Checks

| Suite | Command | Result | Count |
|---|---|---|---|
| **Backend Ruff Lint** | `.venv/bin/ruff check app tests` (in `backend/`) | **PASS** | 0 errors |
| **Voice Engine Ruff Lint** | `voice-engine/.venv/bin/ruff check voice-engine/app voice-engine/tests` | **PASS** | 0 errors |
| **DB Bootstrap + Alembic Cycle** | `bootstrap_db.py` → `stamp 0001_baseline` → `upgrade head` → `verify_db_integrity.py` → `downgrade 0001_baseline` → `upgrade head` | **PASS** | 35 baseline + 9 additive + alembic_version = 45 tables; 0 negative wallets, 0 dup payments, 0 leaked refunds |
| **Backend Unit & Real-Postgres/Redis Integration** | `.venv/bin/pytest tests --cov=app --cov-report=term-missing` (`core = "sysmon"`) | **PASS** | **45 / 45 passed** (49.23s), **85.3% line coverage** (2,732 / 3,204 lines; auth/dependencies 98%, providers/router 98%, support 97%, inference 96%, notifications 93%, config 91%, admin/auth 90%, auth/router 88%, celery 88%, voice 87%, agents 87%, billing 86%, knowledge 85%) |
| **Voice Engine Pipeline, LiveKit Worker & HTTP Tests** | `voice-engine/.venv/bin/pytest voice-engine/tests -v` | **PASS** | **8 / 8 passed** (1.34s) |
| **OpenRouter Free-Fallback Regression Tests** | `node --experimental-strip-types --test tests/openrouter-fallbacks.test.mjs` | **PASS** | **8 / 8 passed** (0.28s) |
| **Frontend TypeScript Check** | `npm --prefix frontend run typecheck` | **PASS** | 0 errors |
| **Frontend Production Build (Standalone)** | `npm --prefix frontend run build` | **PASS** | 18 routes compiled cleanly (including `/api/[...path]` proxy & `/docs`) |
| **Widget Syntax Check** | `node --check frontend/public/widget.js` | **PASS** | 0 syntax errors (includes SSE streaming + fallback, voice state machine, barge-in abort) |
| **Celery Task Direct Execution** | `test_celery_tasks_direct` in `backend/tests/test_coverage_target.py` | **PASS** | All 3 scheduled tasks executed cleanly against real PostgreSQL |
| **Config Validation (YAML/JSON)** | Python `yaml`/`json` validation of `docker-compose.yml`, Prometheus, Grafana, LiveKit | **PASS** | All valid |
| **Locust Load Benchmark** | `locust -f tests/load/locustfile.py --headless -u 25 -r 10 -t 15s` | **PASS** | 1,376 reqs, 0 failures, p95 = 15 ms |

## Blocked / Not Executed in This Environment

| Check | Status | Exact Reason |
|---|---|---|
| **Docker Compose Image Pulls** | **Blocked** | Anonymous Docker Hub pull returned `429 Too Many Requests` for `postgres:16-alpine` and `redis:7-alpine` (tested natively with PostgreSQL 16 + Redis 7 instead). |
| **Live OpenRouter Inference** | **Blocked** | No `OPENROUTER_API_KEY` supplied in VM environment. |
| **Live Supabase Staging Migration** | **Blocked** | No staging `DATABASE_URL` supplied; validated on local PostgreSQL 16. |
| **Live Razorpay Test-Mode Checkout** | **Blocked** | No `rzp_test_*` API credentials supplied; order creation, raw-body HMAC webhook, exact-once deduplication, and refund isolation tested locally. |
| **Live Resend Email Delivery** | **Blocked** | No `RESEND_API_KEY` / verified `MAIL_FROM` supplied; token single-use, email verification gating & session revocation tested directly against Postgres. |
| **Real Speech Weights (Whisper/Sherpa/Kokoro/Silero)** | **Blocked** | No licensed model weights mounted; voice engine honestly returns HTTP 503 rather than fabricating responses. |
| **LiveKit SFU Real-Time WebRTC Load Test** | **Blocked** | No running LiveKit server or browser microphone in headless sandbox; worker token minting, interrupt control channel, and `/sessions` dispatch tested locally. |
| **Playwright E2E Browser Suite** | **Authored, Gated** | Suite added in `tests/e2e/` (`playwright.config.ts`, `platform.spec.ts`, `README.md`), gated behind `RUN_E2E=1`, `RUN_LIVE_VOICE_E2E=1`, and `RUN_RAZORPAY_TEST_E2E=1` so unexecuted live flows are never reported as passed. |
