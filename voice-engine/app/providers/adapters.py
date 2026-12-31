"""Real provider adapters for Silero VAD, Sherpa-ONNX, Faster-Whisper, Kokoro ONNX, and OpenRouter.

Zero fake responses: unavailable adapters explicitly report is_available() == False and
raise ProviderUnavailableError when invoked without valid weights/credentials.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import struct
from collections.abc import AsyncIterator
from typing import Any

import httpx
import numpy as np

from app.config import get_voice_settings
from app.providers.interfaces import (
    ASRProvider,
    AudioChunk,
    LLMProvider,
    ProviderCapabilities,
    ProviderUnavailableError,
    TranscriptResult,
    TTSProvider,
    VADProvider,
)

_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?।])\s+")


def pcm16_to_wav(pcm16: bytes, sample_rate: int, channels: int = 1) -> bytes:
    byte_rate = sample_rate * channels * 2
    block_align = channels * 2
    header = struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF",
        36 + len(pcm16),
        b"WAVE",
        b"fmt ",
        16,
        1,
        channels,
        sample_rate,
        byte_rate,
        block_align,
        16,
        b"data",
        len(pcm16),
    )
    return header + pcm16


def wav_to_pcm16(wav_bytes: bytes) -> tuple[bytes, int, int]:
    if len(wav_bytes) < 44 or wav_bytes[0:4] != b"RIFF" or wav_bytes[8:12] != b"WAVE":
        raise ValueError("INVALID_WAV")
    pos = 12
    fmt: tuple[int, int, int, int] | None = None
    chunks: list[bytes] = []
    while pos + 8 <= len(wav_bytes):
        tag = wav_bytes[pos : pos + 4]
        size = struct.unpack_from("<I", wav_bytes, pos + 4)[0]
        start = pos + 8
        if start + size > len(wav_bytes):
            raise ValueError("CORRUPT_WAV")
        if tag == b"fmt ":
            if size < 16:
                raise ValueError("CORRUPT_WAV")
            audio_fmt, channels, sample_rate, _br, _ba, bits = struct.unpack_from("<HHIIHH", wav_bytes, start)
            fmt = (audio_fmt, channels, sample_rate, bits)
        elif tag == b"data":
            chunks.append(wav_bytes[start : start + size])
        pos = start + size + (size % 2)
    if fmt is None or fmt[0] != 1 or fmt[3] != 16 or fmt[1] not in (1, 2) or not chunks:
        raise ValueError("ONLY_PCM16_WAV")
    return b"".join(chunks), fmt[2], fmt[1]


def split_sentences(text: str) -> list[str]:
    """Split text into sentence segments for incremental TTS playback (supports Devanagari danda)."""
    parts = [p.strip() for p in _SENTENCE_SPLIT_RE.split(text.strip()) if p.strip()]
    return parts if parts else ([text.strip()] if text.strip() else [])


class EnergyVAD(VADProvider):
    """Lightweight deterministic RMS energy VAD used when Silero weights are unavailable."""

    def __init__(self, speech_rms_threshold: float = 0.015) -> None:
        self._threshold = speech_rms_threshold

    @property
    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            name="energy-rms-vad",
            supported_languages=("multilingual",),
            streaming_native=True,
            input_format="pcm16",
            output_format="probability",
        )

    def speech_probability(self, pcm16_frame: bytes, sample_rate: int) -> float:
        if not pcm16_frame:
            return 0.0
        samples = np.frombuffer(pcm16_frame, dtype=np.int16).astype(np.float32) / 32768.0
        if samples.size == 0:
            return 0.0
        rms = float(np.sqrt(np.mean(samples * samples)))
        # Smooth ramp from 0 to 1 around threshold
        return float(max(0.0, min(1.0, rms / (self._threshold * 2.0))))


class SileroVADAdapter(VADProvider):
    """Silero VAD adapter (loads model only when silero-vad + torch are installed)."""

    def __init__(self) -> None:
        self._model: Any = None
        self._fallback = EnergyVAD()
        try:
            from silero_vad import load_silero_vad

            self._model = load_silero_vad()
        except (ImportError, OSError, RuntimeError):
            self._model = None

    @property
    def is_native_silero(self) -> bool:
        return self._model is not None

    @property
    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            name="silero-vad" if self._model is not None else "energy-rms-vad",
            supported_languages=("multilingual",),
            streaming_native=True,
            input_format="pcm16",
            output_format="probability",
        )

    def speech_probability(self, pcm16_frame: bytes, sample_rate: int) -> float:
        if self._model is None:
            return self._fallback.speech_probability(pcm16_frame, sample_rate)
        import torch

        samples = np.frombuffer(pcm16_frame, dtype=np.int16).astype(np.float32) / 32768.0
        if samples.size < 256:
            return 0.0
        tensor = torch.from_numpy(samples)
        with torch.no_grad():
            return float(self._model(tensor, sample_rate).item())


class FasterWhisperASRAdapter(ASRProvider):
    """Chunked incremental Faster-Whisper ASR adapter (requires local/mounted model weights)."""

    def __init__(self) -> None:
        self._settings = get_voice_settings()
        self._model: Any = None

    @property
    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            name="faster-whisper",
            supported_languages=("en", "hi", "multilingual"),
            streaming_native=False,  # VAD-gated chunked transcription
            input_format="pcm16",
            output_format="text",
            internal_cost_per_unit_usd=0.003,
        )

    def is_available(self) -> bool:
        path = self._settings.whisper_model_path
        if not path or not os.path.exists(path):
            return False
        try:
            import faster_whisper  # noqa: F401

            return True
        except ImportError:
            return False

    def _ensure_model(self) -> Any:
        if self._model is None:
            if not self.is_available():
                raise ProviderUnavailableError("Faster-Whisper weights or package not installed")
            from faster_whisper import WhisperModel

            self._model = WhisperModel(
                self._settings.whisper_model_path,
                device=self._settings.whisper_device,
                compute_type=self._settings.whisper_compute_type,
            )
        return self._model

    async def transcribe(self, pcm16_audio: bytes, sample_rate: int, language: str = "en") -> TranscriptResult:
        model = self._ensure_model()
        samples = np.frombuffer(pcm16_audio, dtype=np.int16).astype(np.float32) / 32768.0
        duration = float(samples.size) / float(sample_rate or 16000)

        def _run() -> str:
            segments, _info = model.transcribe(
                samples,
                language=language[:2] if language else None,
                vad_filter=True,
                beam_size=1,
            )
            return " ".join(seg.text.strip() for seg in segments if seg.text.strip()).strip()

        text = await asyncio.to_thread(_run)
        return TranscriptResult(
            text=text,
            language=language or "en",
            is_final=True,
            duration_seconds=duration,
            provider="faster-whisper",
        )


class SherpaOnnxASRAdapter(ASRProvider):
    """Sherpa-ONNX offline/streaming ASR adapter."""

    def __init__(self) -> None:
        self._settings = get_voice_settings()
        self._recognizer: Any = None

    @property
    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            name="sherpa-onnx-asr",
            supported_languages=("en",),
            streaming_native=False,
            input_format="pcm16",
            output_format="text",
            internal_cost_per_unit_usd=0.0025,
        )

    def is_available(self) -> bool:
        if not self._settings.sherpa_asr_config_json:
            return False
        try:
            import sherpa_onnx  # noqa: F401

            return True
        except ImportError:
            return False

    async def transcribe(self, pcm16_audio: bytes, sample_rate: int, language: str = "en") -> TranscriptResult:
        if not self.is_available():
            raise ProviderUnavailableError("Sherpa-ONNX ASR is not configured or installed")
        import sherpa_onnx

        if self._recognizer is None:
            cfg = json.loads(self._settings.sherpa_asr_config_json)
            self._recognizer = sherpa_onnx.OfflineRecognizer(**cfg)

        samples = np.frombuffer(pcm16_audio, dtype=np.int16).astype(np.float32) / 32768.0
        duration = float(samples.size) / float(sample_rate or 16000)

        def _decode() -> str:
            stream = self._recognizer.create_stream()
            stream.accept_waveform(sample_rate, samples.tolist())
            self._recognizer.decode_stream(stream)
            return str(stream.result.text).strip()

        text = await asyncio.to_thread(_decode)
        return TranscriptResult(
            text=text, language=language, is_final=True, duration_seconds=duration, provider="sherpa-onnx"
        )


class KokoroTTSAdapter(TTSProvider):
    """Kokoro ONNX incremental sentence-level TTS adapter (English verified)."""

    def __init__(self) -> None:
        self._settings = get_voice_settings()
        self.speed = 1.0
        self._kokoro: Any = None

    @property
    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            name="kokoro-onnx",
            supported_languages=("en", "hi"),
            streaming_native=False,  # Sentence-level incremental chunks
            input_format="text",
            output_format="pcm16",
            voices=("af_heart", "af_bella", "am_adam", "bf_emma", "bm_george", "hf_alpha", "hm_omega"),
            internal_cost_per_unit_usd=0.0015,
        )

    def is_available(self) -> bool:
        if not self._settings.kokoro_model_path or not self._settings.kokoro_voices_path:
            return False
        if not (os.path.exists(self._settings.kokoro_model_path) and os.path.exists(self._settings.kokoro_voices_path)):
            return False
        try:
            import kokoro_onnx  # noqa: F401

            return True
        except ImportError:
            return False

    async def synthesize_stream(
        self, text: str, voice: str = "default", language: str = "en", *, speed: float | None = None
    ) -> AsyncIterator[AudioChunk]:
        if not self.is_available():
            raise ProviderUnavailableError("Kokoro ONNX weights or package not installed")
        from kokoro_onnx import Kokoro

        if self._kokoro is None:
            self._kokoro = Kokoro(self._settings.kokoro_model_path, self._settings.kokoro_voices_path)

        selected_voice = voice if voice and voice != "default" else "af_heart"
        for sentence in split_sentences(text):
            samples, sample_rate = await asyncio.to_thread(
                self._kokoro.create, sentence, voice=selected_voice, speed=speed if speed is not None else self.speed, lang="hi" if language == "hi" else ("en-gb" if selected_voice.startswith("b") else "en-us")
            )
            pcm16 = (np.clip(samples, -1.0, 1.0) * 32767.0).astype(np.int16).tobytes()
            yield AudioChunk(pcm16=pcm16, sample_rate=int(sample_rate), channels=1)


class OpenRouterStreamingLLM(LLMProvider):
    """Streaming SSE OpenRouter LLM adapter."""

    def __init__(self) -> None:
        self._settings = get_voice_settings()

    @property
    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            name="openrouter",
            supported_languages=("en", "hi", "multilingual"),
            streaming_native=True,
            input_format="messages",
            output_format="text_stream",
            timeout_seconds=45.0,
        )

    def is_available(self) -> bool:
        return bool(self._settings.openrouter_api_key)

    async def stream_chat(
        self, model: str, messages: list[dict[str, str]], max_tokens: int = 512
    ) -> AsyncIterator[str]:
        if not self.is_available():
            raise ProviderUnavailableError("OPENROUTER_API_KEY is not configured")
        url = f"{self._settings.openrouter_base_url.rstrip('/')}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self._settings.openrouter_api_key}",
            "Content-Type": "application/json",
            "X-Title": "Vachaspati AI Voice Engine",
        }
        payload = {
            "model": model or self._settings.openrouter_default_model,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": 0.2,
            "stream": True,
        }
        async with (
            httpx.AsyncClient(timeout=httpx.Timeout(connect=8.0, read=45.0, write=8.0, pool=8.0)) as client,
            client.stream("POST", url, headers=headers, json=payload) as resp,
        ):
            if resp.status_code >= 400:
                raise ProviderUnavailableError(f"OPENROUTER_HTTP_{resp.status_code}")
            async for line in resp.aiter_lines():
                if not line or not line.startswith("data:"):
                    continue
                raw = line[5:].strip()
                if raw == "[DONE]":
                    break
                try:
                    event = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                delta = (event.get("choices") or [{}])[0].get("delta", {}).get("content")
                if isinstance(delta, str) and delta:
                    yield delta
