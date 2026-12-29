# Test Results — Vāchaspati AI v2.0.0-rc.1

**Date:** 2026-12-29  
**Branch:** `feat/fastapi-livekit-architecture` (from baseline `df8b97e`)  
**Environment:** Linux VM (Ubuntu 24.04), Python 3.12.16, Node.js v22.23.5, native PostgreSQL 16, native Redis 7

## Summary of Executed Checks

| Suite | Command | Result | Count |
|---|---|---|---|
| **Backend Ruff Lint** | `backend/.venv/bin/ruff check backend/app backend/tests` | **PASS** | 0 errors |
| **Voice Engine Ruff Lint** | `voice-engine/.venv/bin/ruff check voice-engine/app voice-engine/tests` | **PASS** | 0 errors |
| **DB Bootstrap + Alembic Cycle** | `bootstrap_db.py` → `stamp 0001_baseline` → `upgrade head` → `verify_db_integrity.py` → `downgrade 0001_baseline` → `upgrade head` | **PASS** | 35 baseline + 9 additive + alembic_version = 45 tables; 0 negative wallets, 0 dup payments, 0 leaked refunds |
| **Backend Unit & Real-Postgres/Redis Integration** | `backend/.venv/bin/pytest backend/tests -v --cov=backend/app` | **PASS** | **32 / 32 passed** (20.34s), **53% line coverage** overall (core 78–100%, full admin/auth/billing/knowledge/credits verified) |
| **Voice Engine Pipeline & HTTP Tests** | `voice-engine/.venv/bin/pytest voice-engine/tests -v` | **PASS** | **5 / 5 passed** (2.23s) |
| **OpenRouter Free-Fallback Regression Tests** | `node --experimental-strip-types --test tests/openrouter-fallbacks.test.mjs` | **PASS** | **8 / 8 passed** (0.24s) |
| **Frontend TypeScript Check** | `npm --prefix frontend run typecheck` | **PASS** | 0 errors |
| **Frontend Production Build (Standalone)** | `npm --prefix frontend run build` | **PASS** | 18 routes compiled cleanly (including `/api/[...path]` proxy & `/docs`) |
| **Widget & Legacy Worker Syntax** | `node --check frontend/public/widget.js && node --check worker/server.mjs` | **PASS** | 0 syntax errors |
| **Celery Task Registration** | `python -c "import app.tasks.celery_app ..."` | **PASS** | 3 tasks registered |
| **Config Validation (YAML/JSON)** | Python `yaml`/`json` validation of `docker-compose.yml`, Prometheus, Grafana, LiveKit | **PASS** | All valid |
| **Locust Load Benchmark** | `locust -f tests/load/locustfile.py --headless -u 25 -r 10 -t 15s` | **PASS** | 1,376 reqs, 0 failures, p95 = 15 ms |

## Blocked / Not Executed in This Environment

| Check | Status | Exact Reason |
|---|---|---|
| **Docker Compose Image Pulls** | **Blocked** | Anonymous Docker Hub pull returned `429 Too Many Requests` for `postgres:16-alpine` and `redis:7-alpine` (tested natively with PostgreSQL 16 + Redis 7 instead). |
| **Live OpenRouter Inference** | **Blocked** | No `OPENROUTER_API_KEY` supplied in VM environment. |
| **Live Supabase Staging Migration** | **Blocked** | No staging `DATABASE_URL` supplied; validated on local PostgreSQL 16. |
| **Live Razorpay Test-Mode Checkout** | **Blocked** | No `rzp_test_*` API credentials supplied; raw-body HMAC webhook, exact-once deduplication, and refund isolation tested locally. |
| **Live Resend Email Delivery** | **Blocked** | No `RESEND_API_KEY` / verified `MAIL_FROM` supplied; token single-use & revocation tested directly against Postgres. |
| **Real Speech Weights (Whisper/Sherpa/Kokoro/Silero)** | **Blocked** | No licensed model weights mounted; voice engine honestly returns HTTP 503 rather than fabricating responses. |
| **LiveKit SFU Real-Time WebRTC Load Test** | **Blocked** | No running LiveKit server or browser microphone in headless sandbox. |
| **Playwright E2E Browser Suite** | **Not Run** | Full interactive browser E2E requires live credentials + external model weights + running LiveKit SFU. |
