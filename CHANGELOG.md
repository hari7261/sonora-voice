# Changelog

All notable changes to **Vāchaspati AI** (`sonora-voice`) are documented in this file.

## [2.0.0-rc.2] — 2026-12-30

### Added
- **LiveKit Room-Worker Entrypoint (`voice-engine/app/orchestration/livekit_worker.py`):** Connects real LiveKit audio tracks and reliable data channels (`interrupt` barge-in, transcripts, state updates) to `VoiceTurnOrchestrator`, with periodic `/meter` and final `/end` control-plane callbacks.
- **Voice Engine Session Dispatch Endpoints:** Added `GET /sessions`, `POST /sessions/join`, and `POST /sessions/{session_id}/stop` in `voice-engine/app/main.py` with dual service authentication and concurrency enforcement; wired automatic worker dispatch from `backend/app/voice/router.py`.
- **Widget SSE Token Streaming (`frontend/public/widget.js`):** Added real `/chat/stream` Server-Sent Events streaming with automatic fallback to `/chat`, restored missing `setVoiceState` and `stopPlaybackAndStream` helpers, and added audio context/stream cleanup on cancel/close.
- **Playwright E2E Suite (`tests/e2e/`):** Added `playwright.config.ts`, `platform.spec.ts`, and `README.md` covering public routes, widget script integrity, auth/agent/key/support/logout, superadmin redirect, and cross-tenant isolation, honestly gated behind `RUN_E2E=1`, `RUN_LIVE_VOICE_E2E=1`, and `RUN_RAZORPAY_TEST_E2E=1`.
- **Expanded Backend & Voice Test Coverage:** Added `backend/tests/test_providers_runtime_and_tasks.py`, `backend/tests/test_coverage_deep.py`, `backend/tests/test_coverage_target.py`, and `voice-engine/tests/test_livekit_worker.py`. Configured `[tool.coverage.run] core = "sysmon"` in `backend/pyproject.toml` so async SQLAlchemy greenlet switches are tracked accurately. Backend coverage reached **85.3% (45/45 passed)**; voice engine reached **8/8 passed**.
- **Updated `SUPERADMIN.md`:** Aligned documentation with the FastAPI control plane, Alembic migrations, Voice Engine, Redis, `public_visible` incident isolation, redacted audit logs, and composite rate-limit keys.

## [2.0.0-rc.1] — 2026-12-29

### Added
- **Authoritative FastAPI Control Plane (`backend/`):** Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2.0 Async (`asyncpg` with `statement_cache_size=0` for Supabase PgBouncer), Alembic baseline + strictly additive revision `0002_platform_extensions`.
- **Independent Voice Engine (`voice-engine/`):** Provider-agnostic VAD/ASR/LLM/TTS interfaces, verified model registry (source, license, streaming flags, hardware requirements), Silero VAD + RMS energy fallback, Faster-Whisper, Sherpa-ONNX, Kokoro ONNX, OpenRouter streaming LLM, bounded audio queues, VAD end-of-turn detection, barge-in cancellation preserving spoken prefix, and REST `/transcribe`/`/synthesize` parity.
- **Durable Credit Reservations:** `vachaspati_credit_reservations` lifecycle table (`reserved` → `settled` | `refunded` | `expired`) with idempotent reconciliation job.
- **Real-Time LiveKit Voice Sessions:** `POST /api/v1/agents/{id}/voice/session` minting short-lived signed JWTs + internal service metering callbacks (`/meter`, `/end`).
- **Modular Knowledge Base (RAG) & Controlled Tools:** Tenant-scoped PostgreSQL FTS chunk retrieval with `<retrieved_reference_data>` prompt fencing; outbound HTTP tools with strict SSRF IP/scheme blocklist and human confirmation gate.
- **Background Tasks (Celery + Redis):** Scheduled reservation reconciliation (2m), rate-limit retention cleanup (15m), OpenRouter free catalog sync (1h).
- **Observability & Infrastructure:** Structured JSON logging with automatic secret redaction, `X-Correlation-Id`, Prometheus `/metrics` (internal-token gated), Grafana dashboard JSON, alert rules, multi-stage non-root Dockerfiles, Docker Compose stack, hardened Nginx config, and expanded GitHub Actions CI.
- **Frontend Monorepo & Proxy:** Moved Next.js 15 app to `frontend/` preserving Git history, replaced duplicated API routes with thin raw-body-preserving proxy `frontend/app/api/[...path]/route.ts`, added `/docs` developer portal, typed API client, and upgraded `public/widget.js` with duplicate-init guard, voice state machine, Escape-key close, and media cleanup.

### Fixed
- **BUG-01 (High):** Fixed swapped `credits` and `status_code` columns on failed usage inserts in `finish_usage()`.
- **BUG-02 (High):** Fixed double-division undercharging on console test STT/TTS requests.
- **SEC-01 (High):** Added `public_visible` column on `vachaspati_service_incidents`; internal Razorpay refund review incidents are no longer leaked in customer notifications.
- **SEC-02 (Medium):** Composite IP+email rate-limit key on Super Admin login prevents email-only DoS lockout.
- **SEC-03 (Medium):** Composite IP+email rate-limit keys on password reset and email verification requests.
- **SEC-04 (Medium):** Automatic secret/token redaction before persisting admin audit details.
- **SEC-05 (Medium):** Restricted `viewer` role from spending workspace credits via `/api/console/agents/{id}/test`.
- **SEC-06 (Medium):** Prevented CORS `Origin` reflection on unapproved widget error responses.
- **Alembic async commit:** Fixed `env.py` to use `connectable.begin()` so migrations commit cleanly on SQLAlchemy 2.0 async.
- **Vanilla Postgres bootstrap:** `scripts/bootstrap_db.py` creates `anon`/`authenticated` `NOLOGIN` roles when absent on local/CI PostgreSQL.

### Changed
- Preserved all 35 baseline tables in `vachaspati_private`, `scrypt-v1` password hashes, AES-256-GCM TOTP secrets, `vch_` API key format, Razorpay raw-body HMAC webhook contract, and OpenRouter zero-priced free fallback policy.
