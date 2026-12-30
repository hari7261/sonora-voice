# Multi-stage Dockerfile for Vachaspati AI Voice Engine
FROM python:3.12-slim AS builder
WORKDIR /build
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN apt-get update && apt-get install -y --no-install-recommends gcc g++ && rm -rf /var/lib/apt/lists/*
COPY pyproject.toml ./
COPY app ./app
# Install base engine. Add optional extras (e.g. ".[pipecat,asr-whisper,kokoro]") in GPU/CPU model builds.
RUN pip install --prefix=/install .

FROM python:3.12-slim AS runtime
WORKDIR /srv/voice-engine
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PORT=8080
RUN groupadd -r voice && useradd -r -g voice voice
COPY --from=builder /install /usr/local
COPY app ./app
USER voice
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/health', timeout=3)" || exit 1
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080"]
