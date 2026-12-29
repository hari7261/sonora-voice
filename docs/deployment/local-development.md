# Local Development Guide — Vāchaspati AI

## Prerequisites
- Python 3.12+ (`uv` recommended)
- Node.js 22+ & npm
- PostgreSQL 16 (native or Docker) & Redis 7

## 1. Environment Setup
```bash
cp .env.example .env
# Edit .env with local PostgreSQL/Redis URLs and any sandbox provider keys
```

## 2. Database Bootstrap & Alembic
```bash
export DATABASE_URL="postgresql://vachaspati:localdev_change_me@127.0.0.1:5432/vachaspati"
export DATABASE_SSL_MODE=disable
python scripts/bootstrap_db.py
alembic -c backend/alembic.ini stamp 0001_baseline
alembic -c backend/alembic.ini upgrade head
python scripts/verify_db_integrity.py
```

## 3. Run Services Locally
```bash
# Control Plane (FastAPI)
uv pip install --python backend/.venv/bin/python -e "./backend[dev]"
backend/.venv/bin/uvicorn app.main:app --app-dir backend --reload --port 8000

# Voice Engine (optional local model weights)
uv pip install --python voice-engine/.venv/bin/python -e "./voice-engine[dev]"
voice-engine/.venv/bin/uvicorn app.main:app --app-dir voice-engine --reload --port 8080

# Frontend (Next.js 15)
npm --prefix frontend install
BACKEND_INTERNAL_URL=http://127.0.0.1:8000 npm --prefix frontend run dev
```

## 4. Docker Compose Option
```bash
docker compose --profile local-db up --build
# Full stack including LiveKit, voice-engine, Prometheus, and Grafana:
docker compose --profile full up --build
```
*(Note: Anonymous Docker Hub pulls may hit rate limits; authenticate or use native services for CI/local testing.)*
