# Test Strategy — Vāchaspati AI

Tests are separated into four explicit tiers so mocked checks never mask missing external integrations:

1. **Deterministic Unit Tests** (zero network/external creds):
   - `backend/tests/test_security_and_crypto.py` — `scrypt-v1`, AES-256-GCM TOTP + replay, API key hashing, log redaction, SSRF blocklist, domain/origin check, PCM16 WAV validator, OpenRouter free-only filter/order/history/prompt fencing.
   - `tests/openrouter-fallbacks.test.mjs` — Original Node regression suite preserved and green.
   - `voice-engine/tests/test_pipeline.py` — VAD, bounded queue backpressure, Hindi/Devanagari + English sentence splitting, full turn latency metrics, barge-in cancellation preserving spoken prefix.
2. **Local Real-Service Integration Tests** (real PostgreSQL 16 + real Redis 7):
   - `scripts/bootstrap_db.py` + Alembic `stamp 0001_baseline` → `upgrade head` → `verify_db_integrity.py` → `downgrade` → `upgrade head`.
   - `backend/tests/test_auth_and_tenancy.py`, `test_credits_and_billing.py`, `test_admin_and_knowledge.py`, `test_api_parity_full.py`, `test_widget_and_ops.py`.
3. **Frontend Verification**:
   - `tsc --noEmit`, `next build` (standalone), `node --check frontend/public/widget.js`, `node --check worker/server.mjs`.
4. **Load Benchmarking & External Sandbox / Production Smoke Tests**:
   - `tests/load/locustfile.py` against live Uvicorn + real PostgreSQL + real Redis.
   - External credential-dependent tests (live OpenRouter, Supabase staging, Razorpay test mode, Resend, LiveKit Cloud/SFU, mounted Whisper/Kokoro/Sherpa weights) are explicitly tracked as **blocked / not externally verified** in `production-readiness.md` until credentials and model weights are supplied.
