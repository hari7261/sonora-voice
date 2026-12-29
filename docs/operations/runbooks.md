# Operational Runbooks — Vāchaspati AI

1. **PostgreSQL Outage:** Check `/health/ready`, Supabase status, and transaction pooler connections. FastAPI fails closed (503) rather than dropping financial consistency. Verify no partial commits occurred via `scripts/verify_db_integrity.py` after recovery.
2. **OpenRouter Provider Outage:** Verify `/superadmin` → Service Health and Free AI fallbacks. Refresh live catalog (`POST /api/admin/openrouter-fallbacks {"action":"sync"}`). If catalog is down, platform automatically fails closed to the agent's primary model rather than risking unverified paid routing.
3. **Voice Worker Crash:** Celery beat reconciles abandoned `vachaspati_credit_reservations` every 2 minutes, refunding reserved credits and releasing concurrency slots. Check Docker/systemd logs for OOM; verify `max_audio_queue_frames` and `max_concurrent_sessions`.
4. **Redis Failure:** Control plane rate limiting gracefully degrades to PostgreSQL (`vachaspati_login_attempts` / `vachaspati_request_limits`). Wallet balances are NEVER stored solely in Redis. Celery jobs pause until Redis recovers and resume with `task_acks_late=True`.
5. **Payment Webhook Failure:** Check Razorpay dashboard delivery logs for HTTP 401 (secret mismatch) or 503 (DB outage). Because webhooks deduplicate by `x-razorpay-event-id`, replaying failed events is completely safe and exact-once.
6. **Abandoned Credit Reservations:** Run `POST /api/admin/reservations` (as `superadmin`/`finance`) or wait for the 2-minute Celery beat job `vachaspati.reconcile_reservations`.
7. **Deployment Rollback:** Switch Nginx/Vercel traffic back to baseline commit `df8b97e`. All Alembic `0002_platform_extensions` changes are strictly additive, so legacy Next.js routes stay schema-compatible.
8. **High CPU / Memory:** Scale `backend` Uvicorn workers horizontally; cap `voice-engine` concurrency via `MAX_CONCURRENT_SESSIONS`; monitor `vachaspati_http_request_duration_seconds` p95 alert.
