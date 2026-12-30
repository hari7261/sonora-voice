# Vāchaspati AI — Multi-Tenant Real-Time Voice & Speech AI Agent SaaS

Production-oriented monorepo architecture separating presentation, business control plane, and real-time voice inference.

## Repository Structure

```text
sonora-voice/
├── frontend/          # Next.js 15 App Router + TypeScript + Tailwind v4 + shadcn/ui + thin /api proxy + public/widget.js
├── backend/           # Authoritative FastAPI control plane (Python 3.12, SQLAlchemy 2.0 Async, Alembic, Celery)
├── voice-engine/      # Independent Python voice engine (Pipecat/LiveKit, Silero VAD, Sherpa-ONNX, Faster-Whisper, Kokoro)
├── infrastructure/    # Nginx, LiveKit SFU, Prometheus alerts, Grafana dashboard JSON
├── supabase/          # Preserved historical SQL migrations (35 baseline tables in vachaspati_private)
├── scripts/           # Safe local DB bootstrap & read-only integrity verifier
├── tests/             # Shared fallback regression tests & Locust load tests
├── worker/            # Legacy Node.js Sherpa-ONNX worker (preserved for rollback reference)
├── docs/              # Audit, target architecture, migration plan, API parity, security threat model, runbooks
├── docker-compose.yml # Reproducible local/staging multi-service stack
└── .github/workflows/ # CI quality gates (backend, voice-engine, frontend, secret scan)
```

## Quick Start

```bash
cp .env.example .env

# 1. Bootstrap local/CI PostgreSQL & apply Alembic extensions
export DATABASE_URL="postgresql://vachaspati:localdev_change_me@127.0.0.1:5432/vachaspati"
export DATABASE_SSL_MODE=disable
python scripts/bootstrap_db.py
alembic -c backend/alembic.ini stamp 0001_baseline
alembic -c backend/alembic.ini upgrade head
python scripts/verify_db_integrity.py

# 2. Run control plane
backend/.venv/bin/uvicorn app.main:app --app-dir backend --reload --port 8000

# 3. Run frontend (proxies /api/* to BACKEND_INTERNAL_URL)
BACKEND_INTERNAL_URL=http://127.0.0.1:8000 npm --prefix frontend run dev
```

## Documentation

- Architecture: [current-state.md](docs/architecture/current-state.md) · [target-state.md](docs/architecture/target-state.md) · [voice-pipeline.md](docs/architecture/voice-pipeline.md)
- Migration: [migration-plan.md](docs/migration/migration-plan.md) · [api-parity-matrix.md](docs/migration/api-parity-matrix.md) · [database-compatibility.md](docs/migration/database-compatibility.md)
- Security: [threat-model.md](docs/security/threat-model.md) · [SUPERADMIN.md](SUPERADMIN.md)
- Deployment: [local-development.md](docs/deployment/local-development.md) · [production.md](docs/deployment/production.md)
- Operations: [runbooks.md](docs/operations/runbooks.md) · [cost-model.md](docs/operations/cost-model.md) · [developer-guide.md](docs/api/developer-guide.md)
- Release: [production-readiness.md](docs/production-readiness.md) · [CHANGELOG.md](CHANGELOG.md)
