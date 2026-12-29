# Security Review & Remediation Summary — Vāchaspati AI

## 1. Remediated Findings from Audit

| ID | Severity | Status | Fix Applied & Test Proof |
|---|---|---|---|
| **BUG-01** | High | **Fixed & Verified** | `credits/service.py:finish_usage` writes `credits=0` and real HTTP `status_code` on failed calls. Verified by `test_bug01_finish_usage_failure_records_zero_credits_and_real_status`. |
| **BUG-02** | High | **Fixed & Verified** | `agents/router.py:run_agent_test` passes raw seconds (STT) and chars (TTS) so `reserve_credits` divides by `unit_size` exactly once. |
| **SEC-01** | High | **Fixed & Verified** | Added `public_visible boolean` to `vachaspati_service_incidents`; Razorpay refund incidents insert `public_visible=false`; notifications endpoint filters `WHERE public_visible=true`. Verified by `test_razorpay_webhook_signature_idempotency_and_sec01_refund_isolation`. |
| **SEC-02** | Medium | **Fixed** | Admin login throttle uses composite `admin-login:{email}:{ip}` key preventing email-only remote DoS lockout. |
| **SEC-03** | Medium | **Fixed** | Password reset and email verification throttles use composite IP+email keys. |
| **SEC-04** | Medium | **Fixed** | Admin audit writer passes payload through `redact_mapping()` stripping passwords, tokens, keys, secrets, OTPs, and auth headers. Verified by `test_log_redaction`. |
| **SEC-05** | Medium | **Fixed & Verified** | `viewer` role excluded from billable `/api/console/agents/{id}/test` POST. Verified by `test_cross_tenant_isolation_and_api_keys`. |
| **SEC-06** | Medium | **Fixed & Verified** | Widget routes validate approved origin before returning CORS headers; rejected origins receive 403 with zero `Access-Control-Allow-Origin` header. Verified by `test_sec06_widget_rejects_unapproved_origin_without_cors_reflection`. |
| **SSRF** | High (new feature) | **Fixed & Verified** | Outbound agent tools block non-HTTP(S), localhost, RFC1918 private, link-local (`169.254.0.0/16`), and metadata IPs at creation AND execution (with DNS resolution & `follow_redirects=False`). Verified by parametrized `test_ssrf_blocks_unsafe_urls`. |
| **RAG Injection** | Medium (new feature) | **Fixed & Verified** | Retrieved tenant chunks fenced inside `<retrieved_reference_data>` marked untrusted; strict `account_id` + `agent_knowledge` join prevents cross-tenant retrieval. Verified by `test_knowledge_rag_isolation_and_tool_ssrf_gate`. |

## 2. Remaining Operational Security Requirements (Pre-Production)
- Configure least-privilege PostgreSQL role scoped strictly to `vachaspati_private` (do not run prod as superuser).
- Enable TLS termination (HTTPS/WSS) at reverse proxy / load balancer and set `ENV=production`, `TRUST_PROXY_HEADERS=true` ONLY behind a trusted proxy.
- Rotate any placeholder/test keys before go-live (`ADMIN_MFA_ENCRYPTION_KEY`, `INTERNAL_SERVICE_TOKEN`, `SHERPA_WORKER_SECRET`, `LIVEKIT_API_SECRET`).
- Configure TURN/TLS for LiveKit and firewall internal ports (`5432`, `6379`, `8000`, `8080`, `9090`, `3001`).
- Run external dynamic scanning (DAST / OWASP ZAP) and independent compliance/privacy review before charging customers.
