# Security Threat Model — Vāchaspati AI

Aligned with OWASP Top 10 (2021) and OWASP API Security Top 10 (2023).

## 1. Critical Assets
1. Customer credentials (`password_hash`), active sessions, password reset & email verification tokens.
2. Super Admin credentials, AES-256-GCM encrypted TOTP secrets, admin sessions, audit logs.
3. Tenant data isolation (agents, instructions, approved domains, conversations, messages, knowledge chunks, support tickets).
4. Financial ledger (`wallet_credits`, `vachaspati_credit_ledger`, `vachaspati_credit_reservations`, `vachaspati_payment_orders`, `vachaspati_payment_events`).
5. Provider secrets (`OPENROUTER_API_KEY`, `RAZORPAY_*`, `RESEND_API_KEY`, `LIVEKIT_API_SECRET`, `INTERNAL_SERVICE_TOKEN`).
6. Customer API keys (`vch_*`).

## 2. Trust Boundaries
- **Public internet → Frontend / Widget proxy:** Untrusted traffic; origin allowlists are browser controls, NOT authentication.
- **Authenticated browser → FastAPI:** Cookie-authenticated; requires CSRF origin check on state-changing requests.
- **Developer client → `/api/v1/*`:** Bearer API key authenticated; requires exact scope check and tenant binding.
- **Razorpay → `/api/billing/webhook`:** Signed raw body HMAC-SHA256 + exact-once event ID deduplication.
- **Browser WebRTC → LiveKit → Voice Engine:** Short-lived scoped JWT minted by FastAPI only after quota/origin checks.
- **Voice Engine → FastAPI internal metering:** Constant-time verified `X-Internal-Service-Token`; never exposed publicly via Nginx.
- **Agent tool execution → External HTTP:** Untrusted URL/payload boundary; enforced SSRF IP/scheme blocklist.

## 3. Threat Matrix & Mitigations

| Threat (OWASP Ref) | Legacy Risk | Target Mitigation | Verification Test |
|---|---|---|---|
| **Broken Object Level Auth / Cross-Tenant Leak** (API1) | Medium (relying on manual SQL per route) | Centralized tenant-scoped repository helpers + explicit `account_id` checks on every query; 404 on cross-tenant access to prevent ID probing. | `test_agents_tenancy.py`, `test_support.py`, `test_security.py` |
| **Broken Auth & Admin Lockout DoS** (API2) | High (`admin-login:{email}` key only) | Constant-time scrypt verify for unknown users; composite IP+email throttle plus soft per-email cap; TOTP replay counter atomic `UPDATE ... WHERE last_counter < :n`; session invalidation on password reset & disable. | `test_auth.py`, `test_admin_auth.py` |
| **Internal Incident Leakage** (API3 / SEC-01) | High (`notifications` returns refund webhook incidents) | `public_visible` column on `vachaspati_service_incidents`; Razorpay refund incidents default `public_visible=false`; customer endpoint filters `WHERE public_visible=true`. | `test_notifications.py` |
| **CSRF on Cookie Auth** (A01) | Low-Medium | `SameSite=Strict`, `HttpOnly`, `Secure` in prod, strict `Origin` validation against configured `APP_ORIGIN` allowlist on all non-safe methods. | `test_security.py` |
| **Financial Race / Double Charge / Double Refund** (API6) | Medium (BUG-01, BUG-02, no reservation table) | `SELECT ... FOR UPDATE` row locking on account, durable `vachaspati_credit_reservations` state machine, unique idempotency keys (`request_id`), atomic webhook event deduplication, fixed `finishUsage` column order and console test billing. | `test_credits.py`, `test_billing.py` |
| **Webhook Forgery / Replay** (A08) | Low | Raw request body HMAC-SHA256 verification via `hmac.compare_digest`, unique `event_id` insert inside transaction before crediting, server-side amount & currency match. | `test_billing.py` |
| **SSRF via Agent Tools / Config** (API7 / A10) | N/A (new feature) | Resolve DNS and reject loopback, RFC1918 private, link-local (`169.254.0.0/16`), multicast, and non-HTTP(S) schemes before outbound request; strict timeout & response size cap; disable redirects to blocked hosts. | `test_knowledge_tools.py` |
| **Prompt Injection & RAG Data Poisoning** (LLM01) | Low | Strict system prompt confidentiality rules, XML/delimiter fencing around retrieved knowledge chunks explicitly marked untrusted reference data, tool schema validation & confirmation gate for destructive actions. | `test_knowledge_tools.py` |
| **Public Widget Abuse / Resource Exhaustion** (API4) | Medium | Per-IP + origin + agent rate limits (Redis with Postgres fallback), bounded audio upload (10 MB / 120s), bounded audio queues in voice engine, max session duration, concurrent session slot limits. | `test_widget_public.py`, `voice-engine/tests/` |
| **Secret Leakage in Logs / Audit** (A09) | Medium (SEC-04 raw body logged) | Allowlist/redaction filter in structlog and admin audit writer removing passwords, tokens, keys, secrets, OTPs, and raw auth headers. | `test_security.py` |
| **Paid Model Fallback Cost Surprise** (LLM10) | Low | Live catalog verification requiring exact zero prompt/completion/request price + `:free` suffix; fail closed to configured primary only on catalog failure. | `test_openrouter_fallbacks.py` |
| **Raw Audio Retention Privacy Risk** | Low | Raw audio is processed in memory/bounded buffers and **never persisted to disk or database by default**; widget displays microphone indicator and explicit session close cleanup. | Code review & `voice-engine/tests/` |
