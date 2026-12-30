"""Independent Voice Engine HTTP & health entrypoint (supports REST STT/TTS parity + LiveKit worker telemetry)."""

from __future__ import annotations

import hmac

import httpx
from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse, PlainTextResponse
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, generate_latest
from pydantic import BaseModel

from app.config import get_voice_settings
from app.model_registry import list_registry_dicts
from app.orchestration.pipeline import pipecat_available
from app.providers.adapters import (
    FasterWhisperASRAdapter,
    KokoroTTSAdapter,
    OpenRouterStreamingLLM,
    SherpaOnnxASRAdapter,
    SileroVADAdapter,
    pcm16_to_wav,
    wav_to_pcm16,
)
from app.providers.interfaces import ProviderUnavailableError

ACTIVE_SESSIONS = Gauge("vachaspati_voice_engine_active_sessions", "Active real-time voice sessions")
REST_TRANSCRIBE_TOTAL = Counter("vachaspati_voice_engine_transcribe_total", "REST transcribe requests", ["outcome"])
REST_SYNTHESIZE_TOTAL = Counter("vachaspati_voice_engine_synthesize_total", "REST synthesize requests", ["outcome"])

settings = get_voice_settings()
vad_adapter = SileroVADAdapter()
whisper_asr = FasterWhisperASRAdapter()
sherpa_asr = SherpaOnnxASRAdapter()
kokoro_tts = KokoroTTSAdapter()
openrouter_llm = OpenRouterStreamingLLM()

app = FastAPI(title="Vāchaspati AI Voice Engine", version="2.0.0")


def _authorized(request: Request) -> bool:
    secret = settings.sherpa_worker_secret
    supplied = request.headers.get("x-worker-secret", "")
    if not secret or len(secret) < 24 or not supplied:
        return False
    return hmac.compare_digest(secret.encode("utf-8"), supplied.encode("utf-8"))


async def report_session_meter(session_id: str, payload: dict[str, object]) -> None:
    if not settings.control_plane_url or not settings.internal_service_token:
        return
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            await client.post(
                f"{settings.control_plane_url.rstrip('/')}/api/v1/voice/sessions/{session_id}/meter",
                headers={"X-Internal-Service-Token": settings.internal_service_token},
                json=payload,
            )
    except httpx.HTTPError as exc:
        print(f"voice_meter_callback_failed session_id={session_id} err={exc}")


@app.get("/health")
async def health() -> JSONResponse:
    asr_ready = whisper_asr.is_available() or sherpa_asr.is_available()
    tts_ready = kokoro_tts.is_available()
    return JSONResponse(
        {
            "ready": asr_ready or tts_ready,
            "worker_id": settings.worker_id,
            "pipecat_installed": pipecat_available(),
            "livekit_configured": bool(settings.livekit_url and settings.livekit_api_key and settings.livekit_api_secret),
            "vad": vad_adapter.capabilities.name,
            "asr": asr_ready,
            "tts": tts_ready,
            "llm": openrouter_llm.is_available(),
            "max_concurrent_sessions": settings.max_concurrent_sessions,
        }
    )


@app.get("/models")
async def models(request: Request) -> JSONResponse:
    if not _authorized(request):
        return JSONResponse({"error": "Unauthorized"}, status_code=401)
    return JSONResponse({"models": list_registry_dicts()})


@app.get("/metrics")
async def metrics() -> Response:
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.post("/transcribe")
async def transcribe(request: Request) -> JSONResponse:
    if not _authorized(request):
        return JSONResponse({"error": "Unauthorized"}, status_code=401)
    body = await request.body()
    if len(body) > 10 * 1024 * 1024:
        return JSONResponse({"error": "Audio exceeds 10 MB"}, status_code=413)
    try:
        pcm16, sample_rate, _channels = wav_to_pcm16(body)
    except ValueError:
        REST_TRANSCRIBE_TOTAL.labels(outcome="invalid_wav").inc()
        return JSONResponse({"error": "Invalid PCM16 WAV"}, status_code=400)

    duration = len(pcm16) / float(sample_rate * 2)
    if duration < 0.1 or duration > 120.0:
        return JSONResponse({"error": "Invalid duration"}, status_code=400)

    language = request.headers.get("x-language", "en") or "en"
    asr = whisper_asr if whisper_asr.is_available() else (sherpa_asr if sherpa_asr.is_available() else None)
    if asr is None:
        REST_TRANSCRIBE_TOTAL.labels(outcome="unconfigured").inc()
        return JSONResponse({"error": "No ASR model weights configured on voice engine"}, status_code=503)
    try:
        res = await asr.transcribe(pcm16, sample_rate, language=language)
        if not res.text:
            REST_TRANSCRIBE_TOTAL.labels(outcome="empty").inc()
            return JSONResponse({"error": "No speech recognized"}, status_code=422)
        REST_TRANSCRIBE_TOTAL.labels(outcome="ok").inc()
        return JSONResponse({"text": res.text, "duration_seconds": res.duration_seconds, "provider": res.provider})
    except ProviderUnavailableError:
        REST_TRANSCRIBE_TOTAL.labels(outcome="unavailable").inc()
        return JSONResponse({"error": "ASR provider unavailable"}, status_code=503)


class SynthesizeBody(BaseModel):
    text: str = ""
    voice: str = "default"
    language: str = "en"


@app.post("/synthesize")
async def synthesize(body: SynthesizeBody, request: Request) -> Response:
    if not _authorized(request):
        return JSONResponse({"error": "Unauthorized"}, status_code=401)
    text_in = body.text.strip()
    if not text_in or len(text_in) > 5000:
        return JSONResponse({"error": "Invalid text"}, status_code=400)
    if not kokoro_tts.is_available():
        REST_SYNTHESIZE_TOTAL.labels(outcome="unconfigured").inc()
        return PlainTextResponse("No TTS model weights configured on voice engine", status_code=503)
    try:
        pcm_parts: list[bytes] = []
        sample_rate = 24000
        async for chunk in kokoro_tts.synthesize_stream(text_in, body.voice, body.language):
            sample_rate = chunk.sample_rate
            pcm_parts.append(chunk.pcm16)
        wav = pcm16_to_wav(b"".join(pcm_parts), sample_rate, channels=1)
        if len(wav) > 12 * 1024 * 1024:
            return JSONResponse({"error": "Output too large"}, status_code=413)
        REST_SYNTHESIZE_TOTAL.labels(outcome="ok").inc()
        return Response(content=wav, media_type="audio/wav", headers={"Cache-Control": "no-store"})
    except ProviderUnavailableError:
        REST_SYNTHESIZE_TOTAL.labels(outcome="unavailable").inc()
        return JSONResponse({"error": "TTS provider unavailable"}, status_code=503)
