# End-to-End Browser Tests (Playwright)

These Playwright specs exercise the live running Vāchaspati AI stack (`frontend` + FastAPI control plane + PostgreSQL + Redis).

They are intentionally gated behind environment flags so CI and local offline environments never report external-credential-dependent flows as passed when they were not executed.

## Setup

Install Playwright in an isolated directory or globally:

```bash
npm install --no-save @playwright/test
npx playwright install chromium
```

## Run Core E2E Suite

Start PostgreSQL, Redis, FastAPI backend (`127.0.0.1:8000`), and Next.js frontend (`127.0.0.1:3000`), then run:

```bash
RUN_E2E=1 E2E_BASE_URL=http://127.0.0.1:3000 \
  npx playwright test -c tests/e2e/playwright.config.ts
```

## Optional Live Integration Flags

- `RUN_LIVE_VOICE_E2E=1` — requires LiveKit SFU, TLS/TURN, and downloaded Whisper/Sherpa/Kokoro/Silero weights.
- `RUN_RAZORPAY_TEST_E2E=1` — requires Razorpay **test-mode** credentials. Never use live payment keys.
