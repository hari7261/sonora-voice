# Target State Architecture — Vāchaspati AI

## 1. Overview

The target system separates presentation, business control plane, and real-time speech inference into three independently deployable components connected via well-defined protocols:

```mermaid
flowchart LR
    Browser["Browser / Embed Widget"]
    FE["Frontend (Next.js 15 + TS + Tailwind v4)"]
    API["FastAPI Control Plane (Python 3.12 + SQLAlchemy Async)"]
    VE["Voice Engine (Python + Pipecat + LiveKit)"]
    LK["LiveKit SFU (WebRTC)"]
    PG["PostgreSQL (Supabase / vachaspati_private)"]
    RD["Redis (cache, rate limit, Celery broker)"]
    CW["Celery Workers (reconciliation, ingestion, email)"]
    OR["OpenRouter / LLM Providers"]
    RZ["Razorpay"]
    RS["Resend"]
    OBS["Prometheus + Grafana + OTel"]

    Browser -->|HTTPS + Same-Origin Cookie| FE
    FE -->|Thin Proxy / SSR| API
    Browser -->|WebRTC Media| LK
    LK <-->|Audio Tracks + Data| VE
    Browser -->|REST / WS Control| API
    API -->|Async SQL| PG
    API -->|Tokens, Cache, Throttle| RD
    API -->|Tasks| CW
    CW -->|Async/Sync SQL| PG
    CW -->|Email| RS
    VE -->|Session Auth & Metering| API
    VE -->|Streaming LLM| OR
    API -->|Chat / Catalog| OR
    RZ -->|Signed Webhook| API
    API -->|Metrics & Traces| OBS
    VE -->|Metrics & Traces| OBS
```

## 2. Independently Deployable Components

### A. Frontend (`frontend/`)
- Next.js 15 App Router, TypeScript, Tailwind CSS v4, shadcn/ui.
- Owns presentation, UX, dashboards, superadmin console, `/docs` developer portal, and embeddable `public/widget.js`.
- Contains **zero authoritative business logic**. A thin same-origin proxy (`app/api/[...path]/route.ts`) forwards `/api/*` requests (preserving raw bodies for Razorpay webhooks, streaming bodies, `Cookie`/`Set-Cookie`, `Origin`, and `X-Correlation-Id`) to `BACKEND_INTERNAL_URL`.
- SSR layouts fetch session identity via FastAPI `/api/auth/me` and `/api/admin/auth/me`.

### B. FastAPI Control Plane (`backend/`)
- Modular monolith using Python 3.12, FastAPI, Uvicorn, Pydantic v2, SQLAlchemy 2.0 Async (`asyncpg`), Alembic.
- Authoritative source for auth, sessions, CSRF protection, multi-tenancy, RBAC, superadmin MFA, agents, API keys, conversations, credit ledger, reservations, quotas, concurrency slots, Razorpay billing, OpenRouter catalog & fallback registry, knowledge base CRUD/search, agent tools, support, notifications, announcements, service health, audit logs, and real-time voice session minting/metering.
- Exposes OpenAPI schema (`/openapi.json`, `/api/docs`), `/health/live`, `/health/ready`, and protected `/metrics`.

### C. Independent Voice Engine (`voice-engine/`)
- Long-running Python service built with **Pipecat** orchestration and **LiveKit** media transport.
- Provider-agnostic interfaces for VAD, ASR, LLM, TTS, and Embeddings.
- Verified adapters:
  - **VAD:** Silero VAD (with energy-based fallback detector for test/CPU environments).
  - **ASR:** Sherpa-ONNX (streaming/offline), Faster-Whisper (chunked incremental).
  - **TTS:** Sherpa-ONNX TTS, Kokoro ONNX (English/verified languages only; explicitly gated).
  - **LLM:** OpenRouter streaming SSE with ordered free-model fallback support (never falls back to paid when restricted to free).
- Bounded audio queues, end-of-turn detection, barge-in / interruption cancellation of stale LLM + TTS tasks, silence/max-duration timeouts, reconnection handling, incremental credit metering callbacks to FastAPI.
- Preserves non-real-time REST `/transcribe` and `/synthesize` worker endpoints so existing API consumers keep working.

## 3. Data & Messaging Layer
- **PostgreSQL (`vachaspati_private`):** Single authoritative store for all tenant, financial, auth, and operational records. All 35 existing tables preserved; additive tables added via Alembic (`vachaspati_credit_reservations`, `vachaspati_voice_sessions`, `vachaspati_knowledge_sources`, `vachaspati_knowledge_chunks`, `vachaspati_agent_tools`, `vachaspati_tool_executions`, `vachaspati_background_tasks`). Note: `vachaspati_service_incidents` gets an additive `public_visible boolean` column so internal refund incidents are never leaked to customers.
- **Redis:** Ephemeral coordination only — rate limiting, OpenRouter catalog/preference cache, voice worker heartbeats, pub/sub cancellation signals, and Celery broker/result backend. Never the sole source of wallet balances.
- **Celery Workers:** Durable background execution with task tracking table for:
  - Expired credit reservation & abandoned concurrency slot reconciliation.
  - Knowledge base document chunking & embedding ingestion.
  - Transactional email dispatch & retry (Resend).
  - Scheduled OpenRouter free catalog sync.
  - Retention cleanup (`login_attempts`, `request_limits`).

## 4. Security Boundaries
- Private schema (`vachaspati_private`) inaccessible to `anon`/`authenticated` Supabase roles.
- Internal service-to-service endpoints (voice engine → control plane metering, metrics scrape) authenticated via constant-time verified `X-Internal-Service-Token`.
- No secrets in `NEXT_PUBLIC_*`, `public/widget.js`, or logs (structured redaction middleware).
- Short-lived scoped LiveKit access tokens minted server-side only after domain allowlist / session / quota / concurrency checks.
- SSRF guard blocking private/loopback/link-local/metadata IPs on all agent tool HTTP calls.
