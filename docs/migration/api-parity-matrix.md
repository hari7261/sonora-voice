# API Parity Matrix — Legacy Next.js vs FastAPI Control Plane

Every route in `app/api/` at baseline commit `df8b97e` is mapped 1:1 to its authoritative FastAPI route in `backend/app/`. Thin Next.js proxy `frontend/app/api/[...path]/route.ts` forwards same-origin browser/widget/webhook requests seamlessly to FastAPI.

| Legacy Next.js Route | Method(s) | Auth | FastAPI Route | Backend Module | Planned / Target Test Coverage |
|---|---|---|---|---|---|
| `/api/auth/register` | POST | Same-origin | `/api/auth/register` | `auth/router.py` | `test_auth.py` |
| `/api/auth/login` | POST | Same-origin | `/api/auth/login` | `auth/router.py` | `test_auth.py` |
| `/api/auth/logout` | POST | Session cookie + origin | `/api/auth/logout` | `auth/router.py` | `test_auth.py` |
| `/api/auth/me` | GET | Session cookie | `/api/auth/me` | `auth/router.py` | `test_auth.py` |
| `/api/auth/password-reset/request` | POST | Same-origin | `/api/auth/password-reset/request` | `auth/router.py` | `test_auth.py` |
| `/api/auth/password-reset/confirm` | POST | One-time token + origin | `/api/auth/password-reset/confirm` | `auth/router.py` | `test_auth.py` |
| `/api/auth/verify/request` | POST | Credentials + origin | `/api/auth/verify/request` | `auth/router.py` | `test_auth.py` |
| `/api/auth/verify/confirm` | POST | One-time token + origin | `/api/auth/verify/confirm` | `auth/router.py` | `test_auth.py` |
| `/api/console/agents` | GET, POST | Workspace session | `/api/console/agents` | `agents/router.py` | `test_agents_tenancy.py` |
| `/api/console/agents/:id` | PATCH, DELETE | Workspace session (`owner`/`admin`/`dev`; DELETE `owner`/`admin`) | `/api/console/agents/{agent_id}` | `agents/router.py` | `test_agents_tenancy.py` |
| `/api/console/agents/:id/test` | GET, POST | Workspace session (`viewer` GET only; fixed billing!) | `/api/console/agents/{agent_id}/test` | `agents/router.py` | `test_agents_tenancy.py`, `test_credits.py` |
| `/api/console/keys` | GET, POST | Workspace session | `/api/console/keys` | `agents/keys_router.py` | `test_api_keys.py` |
| `/api/console/keys/:id` | DELETE | Workspace session (`owner`/`admin`) | `/api/console/keys/{key_id}` | `agents/keys_router.py` | `test_api_keys.py` |
| `/api/console/usage` | GET | Workspace session | `/api/console/usage` | `usage/router.py` | `test_credits.py` |
| `/api/console/models` | GET | Workspace session | `/api/console/models` | `providers/router.py` | `test_providers.py` |
| `/api/console/plans` | GET | Workspace session | `/api/console/plans` | `billing/router.py` | `test_billing.py` |
| `/api/console/notifications` | GET, POST | Workspace session | `/api/console/notifications` | `notifications/router.py` | `test_notifications.py` (verifies SEC-01 fix) |
| `/api/billing/packages` | GET | Public | `/api/billing/packages` | `billing/router.py` | `test_billing.py` |
| `/api/billing/orders` | GET, POST | Workspace session (`owner`/`admin` POST) | `/api/billing/orders` | `billing/router.py` | `test_billing.py` |
| `/api/billing/webhook` | POST | Raw-body Razorpay HMAC-SHA256 | `/api/billing/webhook` | `billing/router.py` | `test_billing.py` |
| `/api/support/tickets` | GET, POST | Workspace session | `/api/support/tickets` | `support/router.py` | `test_support.py` |
| `/api/support/tickets/:id` | GET, POST | Tenant-scoped session | `/api/support/tickets/{ticket_id}` | `support/router.py` | `test_support.py` |
| `/api/public/catalog` | GET | Public | `/api/public/catalog` | `providers/router.py` | `test_public.py` |
| `/api/public/announcements` | GET | Public | `/api/public/announcements` | `notifications/router.py` | `test_public.py` |
| `/api/v1/agents` | GET, POST | Bearer key (`agents:read`/`agents:write`) | `/api/v1/agents` | `api/v1_router.py` | `test_v1_api.py` |
| `/api/v1/agents/:id` | GET, PATCH, DELETE | Bearer key | `/api/v1/agents/{agent_id}` | `api/v1_router.py` | `test_v1_api.py` |
| `/api/v1/agents/:id/config` | GET | Approved widget origin | `/api/v1/agents/{agent_id}/config` | `api/v1_router.py` | `test_widget_public.py` |
| `/api/v1/agents/:id/chat` | POST, OPTIONS | Approved widget origin + throttle | `/api/v1/agents/{agent_id}/chat` | `api/v1_router.py` | `test_widget_public.py` |
| `/api/v1/agents/:id/transcribe` | POST, OPTIONS | Approved widget origin + throttle | `/api/v1/agents/{agent_id}/transcribe` | `api/v1_router.py` | `test_widget_public.py` |
| `/api/v1/agents/:id/speak` | POST, OPTIONS | Approved widget origin + throttle | `/api/v1/agents/{agent_id}/speak` | `api/v1_router.py` | `test_widget_public.py` |
| `/api/v1/audio/transcriptions` | POST | Bearer key (`audio:write`) | `/api/v1/audio/transcriptions` | `api/v1_router.py` | `test_v1_api.py` |
| `/api/v1/audio/speech` | POST | Bearer key (`audio:write`) | `/api/v1/audio/speech` | `api/v1_router.py` | `test_v1_api.py` |
| `/api/v1/usage` | GET | Bearer key (`usage:read`) | `/api/v1/usage` | `api/v1_router.py` | `test_v1_api.py` |
| `/api/admin/auth/me` | GET | Admin session cookie | `/api/admin/auth/me` | `admin/auth_router.py` | `test_admin_auth.py` |
| `/api/admin/auth/login` | POST | Email + password + TOTP | `/api/admin/auth/login` | `admin/auth_router.py` | `test_admin_auth.py` |
| `/api/admin/auth/logout` | POST | Admin session cookie + origin | `/api/admin/auth/logout` | `admin/auth_router.py` | `test_admin_auth.py` |
| `/api/admin/auth/enroll` | POST | Eligible user session + password | `/api/admin/auth/enroll` | `admin/auth_router.py` | `test_admin_auth.py` |
| `/api/admin/auth/confirm` | POST | Eligible user session + TOTP | `/api/admin/auth/confirm` | `admin/auth_router.py` | `test_admin_auth.py` |
| `/api/admin/openrouter-fallbacks` | GET, POST, PATCH | Admin RBAC | `/api/admin/openrouter-fallbacks` | `admin/router.py` | `test_openrouter_fallbacks.py` |
| `/api/admin/support/:id` | GET, POST | Admin RBAC (`superadmin`/`operations`/`support`) | `/api/admin/support/{ticket_id}` | `admin/router.py` | `test_admin_resources.py` |
| `/api/admin/:resource` | GET, POST | Admin RBAC (18 resources) | `/api/admin/{resource}` | `admin/router.py` | `test_admin_resources.py` |
| `/api/admin/:resource/:id` | PATCH | Admin RBAC (13 mutable resources) | `/api/admin/{resource}/{resource_id}` | `admin/router.py` | `test_admin_resources.py` |

## New Versioned Endpoints Added in Target Architecture

| Endpoint | Method(s) | Auth | Purpose |
|---|---|---|---|
| `/health/live` | GET | Public | Process liveness probe |
| `/health/ready` | GET | Public | DB + Redis readiness probe |
| `/metrics` | GET | Internal token / localhost | Prometheus metrics |
| `/api/v1/agents/{agent_id}/voice/session` | POST, OPTIONS | Approved origin or workspace session | Mint short-lived LiveKit WebRTC room token + voice session record |
| `/api/v1/voice/sessions/{session_id}/end` | POST | Session token / owner / internal | Close voice session & finalize credit settlement |
| `/api/v1/voice/sessions/{session_id}/meter` | POST | Internal service token | Incremental metering callback from Voice Engine |
| `/api/v1/agents/{agent_id}/chat/stream` | POST | Approved origin / Bearer key | SSE streaming LLM reply with cancellation |
| `/api/console/voice-sessions` | GET | Workspace session | Tenant voice session history |
| `/api/console/knowledge` | GET, POST | Workspace session | Tenant knowledge sources CRUD & ingestion trigger |
| `/api/console/knowledge/{source_id}` | GET, DELETE | Workspace session | Inspect status or delete source + chunks |
| `/api/console/knowledge/{source_id}/search` | POST | Workspace session | Tenant-scoped RAG retrieval preview |
| `/api/console/agents/{agent_id}/tools` | GET, POST, DELETE | Workspace session | Controlled agent tool definitions |
| `/api/admin/voice-sessions` | GET | Admin RBAC | Active voice sessions, worker status, latency |
| `/api/admin/reservations` | GET, POST | Admin RBAC (`superadmin`/`finance`) | Inspect/reconcile expired credit reservations |
| `/api/admin/costs` | GET | Admin RBAC (`superadmin`/`finance`/`analyst`) | Cost-model estimates per capability & provider |
