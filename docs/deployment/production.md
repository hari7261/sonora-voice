# Deployment Guides — Staging, Production & Model Hosting

## Staging Deployment
1. Provision a **dedicated staging Supabase PostgreSQL database** (never share production customer records).
2. Configure staging secrets in your orchestrator (never commit `.env`):
   - `ENV=staging`, `DATABASE_SSL_MODE=require`, `DATABASE_STATEMENT_CACHE_SIZE=0`
   - `RAZORPAY_KEY_ID=rzp_test_*`, test webhook secret
   - `ADMIN_MFA_ENCRYPTION_KEY`, `INTERNAL_SERVICE_TOKEN`, `SHERPA_WORKER_SECRET`
3. Back up staging DB, then apply Alembic:
   - Existing schema: `alembic -c backend/alembic.ini stamp 0001_baseline && alembic -c backend/alembic.ini upgrade head`
   - Verify: `python scripts/verify_db_integrity.py`
4. Run smoke checks: `/health/live`, `/health/ready`, `/api/public/catalog`, auth signup/login, Razorpay test-mode webhook, and cross-tenant rejection.

## Production Deployment
- **Frontend:** Deploy `frontend/` to Vercel (set Root Directory = `frontend`, `BACKEND_INTERNAL_URL=https://api.your-domain.example`) OR serve via Docker + Nginx.
- **Control Plane & Celery:** Dedicated Linux host/container (2+ vCPU, 2–4 GB RAM) behind TLS-terminating Nginx/load balancer. Do NOT expose Redis, Celery, or internal `/metrics` publicly.
- **LiveKit Networking & TLS:**
  - TCP `443` / `7880` (WSS signaling via TLS reverse proxy)
  - TCP `7881` (ICE/TCP fallback)
  - UDP `50000–60000` (or muxed `7882/udp` in single-node Compose)
  - Configure a **TURN/TLS relay** on port `443` for restrictive corporate/mobile NATs.
- **Supabase Pooler:** Use port `6543` transaction pooler with `DATABASE_STATEMENT_CACHE_SIZE=0` and a least-privilege role scoped ONLY to `vachaspati_private`.
- **Production Approval:** Never deploy or run destructive schema migrations without explicit sign-off and a fresh `pg_dump`.

## Model Hosting (CPU vs GPU)
| Profile | Hardware | Recommended Models | Notes |
|---|---|---|---|
| **Entry CPU** | 4 vCPU, 8 GB RAM | Silero VAD (MIT) + Sherpa-ONNX Zipformer EN (Apache-2.0) + Sherpa-ONNX Piper | Lowest fixed cost; ~2–4 concurrent sessions |
| **Balanced CPU** | 8 vCPU, 16 GB RAM | Silero VAD + Faster-Whisper `small` int8 (MIT, EN/HI) + Kokoro 82M ONNX (Apache-2.0, EN) | Supports Hindi ASR via Whisper; English TTS via Kokoro |
| **Low-Latency GPU** | 1× L4 / T4 (16–24 GB VRAM) | Silero VAD + Faster-Whisper `small`/`medium` float16 + Kokoro ONNX | Lowest end-of-turn latency; ~12–25 concurrent sessions |

**Licensing note:** Do NOT auto-download large weights inside containers at startup. Mount pre-verified checksummed weights read-only at `/models` and confirm commercial license compatibility for each individual voice checkpoint before enabling it in `/superadmin`.
