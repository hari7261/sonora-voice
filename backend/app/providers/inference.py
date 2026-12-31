"""HTTP client to the independent Voice Engine / Sherpa-ONNX worker for non-real-time REST STT & TTS."""

from __future__ import annotations

import re

import httpx

from app.core.config import get_settings
from app.core.exceptions import AppError, ServiceUnavailableError
from app.core.metrics import PROVIDER_REQUEST_FAILURES

MAX_AUDIO_BYTES = 10 * 1024 * 1024
MAX_OUTPUT_BYTES = 12 * 1024 * 1024

_CLEAN_PATTERNS = [
    (re.compile(r"```[\s\S]*?```"), " "),
    (re.compile(r"`([^`]*)`"), r"\1"),
    (re.compile(r"!\[([^\]]*)\]\([^)]*\)"), r"\1"),
    (re.compile(r"\[([^\]]+)\]\([^)]*\)"), r"\1"),
    (re.compile(r"^\s{0,3}#{1,6}\s+", re.MULTILINE), ""),
    (re.compile(r"^\s{0,3}[-*•+]\s+", re.MULTILINE), ""),
    (re.compile(r"^\s{0,3}\d+\.\s+", re.MULTILINE), ""),
    (re.compile(r"^\s{0,3}>\s?", re.MULTILINE), ""),
    (re.compile(r"(\*\*|__|\*|_|~~)"), ""),
    (re.compile(r"[|~^\\<>]"), " "),
    (re.compile(r"\s*[—–]\s*"), ", "),
    (re.compile(r"\r?\n+"), ". "),
    (re.compile(r"\.\s*\."), "."),
    (re.compile(r"\s{2,}"), " "),
]


def clean_speech_text(raw: str) -> str:
    text = raw
    for pattern, repl in _CLEAN_PATTERNS:
        text = pattern.sub(repl, text)
    return text.strip()


async def transcribe_audio(audio_bytes: bytes, language: str = "en") -> dict[str, object]:
    settings = get_settings()
    base = settings.voice_worker_url
    secret = settings.sherpa_worker_secret
    if not base or not secret:
        raise ServiceUnavailableError("INFERENCE_NOT_CONFIGURED")
    if len(audio_bytes) <= 44 or len(audio_bytes) > MAX_AUDIO_BYTES:
        raise AppError("INVALID_AUDIO_LENGTH", 400)

    async with httpx.AsyncClient(timeout=60.0) as client:
        resp = await client.post(
            f"{base}/transcribe",
            content=audio_bytes,
            headers={
                "Content-Type": "audio/wav",
                "X-Worker-Secret": secret,
                "X-Language": language,
            },
        )
    if resp.status_code == 422:
        raise AppError("No speech detected. Please speak clearly and try again.", 422)
    if resp.status_code == 400:
        raise AppError("Recording must be at least 0.1 seconds long.", 400)
    if resp.status_code >= 400:
        PROVIDER_REQUEST_FAILURES.labels(provider="voice_worker_stt", reason=f"http_{resp.status_code}").inc()
        raise ServiceUnavailableError(f"INFERENCE_HTTP_{resp.status_code}")
    data = resp.json()
    text_out = data.get("text")
    if not isinstance(text_out, str) or not text_out.strip():
        raise ServiceUnavailableError("INFERENCE_EMPTY")
    return {"text": text_out, "duration_seconds": data.get("duration_seconds")}


async def synthesize_speech(text: str, voice: str = "", language: str = "en", *, speed: float = 1.0) -> bytes:
    settings = get_settings()
    base = settings.voice_worker_url
    secret = settings.sherpa_worker_secret
    if not base or not secret:
        raise ServiceUnavailableError("INFERENCE_NOT_CONFIGURED")
    spoken = clean_speech_text(text) or text.strip()
    async with httpx.AsyncClient(timeout=60.0) as client:
        resp = await client.post(
            f"{base}/synthesize",
            json={"text": spoken, "voice": voice or "default", "speed": speed, "language": language},
            headers={
                "Content-Type": "application/json",
                "X-Worker-Secret": secret,
            },
        )
    if resp.status_code >= 400:
        PROVIDER_REQUEST_FAILURES.labels(provider="voice_worker_tts", reason=f"http_{resp.status_code}").inc()
        raise ServiceUnavailableError(f"INFERENCE_HTTP_{resp.status_code}")
    audio = resp.content
    if len(audio) < 44 or len(audio) > MAX_OUTPUT_BYTES:
        raise ServiceUnavailableError("INVALID_WORKER_AUDIO")
    return audio
