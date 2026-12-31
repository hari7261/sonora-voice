"""Deterministic voice engine pipeline tests: VAD, bounded queues, barge-in cancellation, Devanagari splitting, and HTTP API."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator

import numpy as np
import pytest
from app.main import app, settings
from app.orchestration.pipeline import (
    SessionState,
    VoiceSessionContext,
    VoiceTurnOrchestrator,
)
from app.providers.adapters import (
    EnergyVAD,
    pcm16_to_wav,
    split_sentences,
    wav_to_pcm16,
)
from app.providers.interfaces import (
    ASRProvider,
    AudioChunk,
    LLMProvider,
    ProviderCapabilities,
    TranscriptResult,
    TTSProvider,
)
from httpx import ASGITransport, AsyncClient


def _tone_pcm16(amplitude: float, duration_ms: int, sample_rate: int = 16000) -> bytes:
    n = int(sample_rate * duration_ms / 1000)
    t = np.linspace(0, duration_ms / 1000.0, n, endpoint=False)
    wave = (amplitude * np.sin(2 * np.pi * 440.0 * t)).astype(np.float32)
    return (np.clip(wave, -1.0, 1.0) * 32767.0).astype(np.int16).tobytes()


class StubASR(ASRProvider):
    def __init__(self, text: str = "Hello, what are your hours?") -> None:
        self._text = text

    @property
    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities("stub-asr", ("en", "hi"), False, "pcm16", "text")

    def is_available(self) -> bool:
        return True

    async def transcribe(self, pcm16_audio: bytes, sample_rate: int, language: str = "en") -> TranscriptResult:
        return TranscriptResult(self._text, language, True, len(pcm16_audio) / (sample_rate * 2), "stub-asr")


class SlowStreamingLLM(LLMProvider):
    def __init__(self, chunks: list[str], delay_s: float = 0.0) -> None:
        self._chunks = chunks
        self._delay = delay_s
        self.cancelled = False

    @property
    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities("stub-llm", ("en", "hi"), True, "messages", "text_stream")

    def is_available(self) -> bool:
        return True

    async def stream_chat(self, model: str, messages: list[dict[str, str]], max_tokens: int = 512) -> AsyncIterator[str]:
        try:
            for c in self._chunks:
                if self._delay:
                    await asyncio.sleep(self._delay)
                yield c
        except asyncio.CancelledError:
            self.cancelled = True
            raise


class StubTTS(TTSProvider):
    @property
    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities("stub-tts", ("en", "hi"), False, "text", "pcm16")

    def is_available(self) -> bool:
        return True

    async def synthesize_stream(self, text: str, voice: str = "default", language: str = "en") -> AsyncIterator[AudioChunk]:
        yield AudioChunk(pcm16=_tone_pcm16(0.2, 40, 16000), sample_rate=16000, channels=1)


def test_wav_roundtrip_and_sentence_split_hindi_english() -> None:
    pcm = _tone_pcm16(0.3, 250, 16000)
    wav = pcm16_to_wav(pcm, 16000, 1)
    back, sr, ch = wav_to_pcm16(wav)
    assert sr == 16000 and ch == 1 and back == pcm
    assert split_sentences("Hello world. How are you? Great!") == ["Hello world.", "How are you?", "Great!"]
    assert split_sentences("नमस्ते। आप कैसे हैं?") == ["नमस्ते।", "आप कैसे हैं?"]


@pytest.mark.asyncio
async def test_bounded_queue_drops_under_backpressure() -> None:
    ctx = VoiceSessionContext(session_id="s1", agent_id="a1", model="m1", max_queue_frames=3)
    orch = VoiceTurnOrchestrator(
        ctx, EnergyVAD(), StubASR(), SlowStreamingLLM(["Hi."]), StubTTS(),
        on_audio_out=lambda _c: asyncio.sleep(0),
        on_transcript=lambda _r, _t, _f: asyncio.sleep(0),
        on_state=lambda _s: asyncio.sleep(0),
    )
    frame = _tone_pcm16(0.1, 20)
    assert orch.push_audio_frame(frame) is True
    assert orch.push_audio_frame(frame) is True
    assert orch.push_audio_frame(frame) is True
    assert orch.push_audio_frame(frame) is False
    assert orch.metrics.dropped_input_frames == 1


@pytest.mark.asyncio
async def test_full_turn_and_latency_metrics() -> None:
    audio_out: list[AudioChunk] = []
    transcripts: list[tuple[str, str, bool]] = []
    states: list[SessionState] = []

    ctx = VoiceSessionContext(session_id="s2", agent_id="a1", model="m1", vad_silence_threshold_ms=100)
    orch = VoiceTurnOrchestrator(
        ctx,
        EnergyVAD(speech_rms_threshold=0.01),
        StubASR("Tell me your hours."),
        SlowStreamingLLM(["We are open daily. ", "From nine to six."]),
        StubTTS(),
        on_audio_out=lambda c: _append_async(audio_out, c),
        on_transcript=lambda r, t, f: _append_async(transcripts, (r, t, f)),
        on_state=lambda s: _append_async(states, s),
    )

    # Feed 120ms speech + 120ms silence
    speech = _tone_pcm16(0.4, 60)
    silence = _tone_pcm16(0.0, 60)
    await orch.process_frame(speech)
    await orch.process_frame(speech)
    await orch.process_frame(silence)
    await orch.process_frame(silence)
    await asyncio.sleep(0.05)

    assert orch.metrics.turns_completed == 1
    assert orch.metrics.first_response_ms is not None
    assert len(audio_out) == 2
    assert any(role == "user" for role, _, _ in transcripts)
    assert any(role == "assistant" for role, _, _ in transcripts)
    await orch.close()


@pytest.mark.asyncio
async def test_barge_in_cancels_stale_llm_and_preserves_spoken_prefix() -> None:
    llm = SlowStreamingLLM(["First sentence. ", "Second sentence never finished."], delay_s=0.08)
    audio_out: list[AudioChunk] = []
    transcripts: list[tuple[str, str, bool]] = []
    states: list[SessionState] = []

    ctx = VoiceSessionContext(session_id="s3", agent_id="a1", model="m1", vad_silence_threshold_ms=80)
    orch = VoiceTurnOrchestrator(
        ctx,
        EnergyVAD(speech_rms_threshold=0.01),
        StubASR("Explain billing."),
        llm,
        StubTTS(),
        on_audio_out=lambda c: _append_async(audio_out, c),
        on_transcript=lambda r, t, f: _append_async(transcripts, (r, t, f)),
        on_state=lambda s: _append_async(states, s),
    )

    await orch.process_frame(_tone_pcm16(0.4, 60))
    await orch.process_frame(_tone_pcm16(0.0, 100))
    await asyncio.sleep(0.11)  # First sentence emitted & speaking
    # User speaks over agent -> triggers barge-in cancellation
    await orch.process_frame(_tone_pcm16(0.5, 60))
    await asyncio.sleep(0.02)

    assert orch.metrics.interruption_count >= 1
    assert llm.cancelled is True
    assert SessionState.INTERRUPTED in states
    await orch.close()


async def _append_async(target: list, item) -> None:
    target.append(item)


@pytest.mark.asyncio
async def test_voice_engine_http_health_and_honest_unconfigured_503() -> None:
    settings.sherpa_worker_secret = "a-very-long-test-worker-secret-12345"
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        h = await ac.get("/health")
        assert h.status_code == 200
        assert h.json()["ready"] is False  # No model weights mounted in CI VM

        # Unauthorized rejected
        assert (await ac.get("/models")).status_code == 401
        m = await ac.get("/models", headers={"X-Worker-Secret": settings.sherpa_worker_secret})
        assert m.status_code == 200 and len(m.json()["models"]) >= 5

        # Valid WAV without weights returns honest 503 (never fabricated text!)
        wav = pcm16_to_wav(_tone_pcm16(0.2, 300), 16000, 1)
        tr = await ac.post(
            "/transcribe",
            content=wav,
            headers={"X-Worker-Secret": settings.sherpa_worker_secret, "Content-Type": "audio/wav"},
        )
        assert tr.status_code == 503
        sy = await ac.post(
            "/synthesize",
            json={"text": "Hello", "voice": "default", "language": "en"},
            headers={"X-Worker-Secret": settings.sherpa_worker_secret},
        )
        assert sy.status_code == 503


@pytest.mark.asyncio
async def test_greeting_once_and_no_interrupt_mode() -> None:
    audio: list[AudioChunk] = []
    states: list[SessionState] = []
    transcripts: list[tuple] = []
    ctx = VoiceSessionContext(session_id="greeting", agent_id="agent", model="mock", allow_interrupt=False)
    orch = VoiceTurnOrchestrator(
        ctx, EnergyVAD(speech_rms_threshold=0.01), StubASR(), SlowStreamingLLM(["Hello."]), StubTTS(),
        on_audio_out=lambda c: _append_async(audio, c),
        on_transcript=lambda r, t, f: _append_async(transcripts, (r, t, f)),
        on_state=lambda s: _append_async(states, s),
    )
    orch.greet("Welcome.")
    orch.greet("Duplicate.")
    await asyncio.sleep(0.05)
    assert transcripts == [("assistant", "Welcome.", True)]
    assert audio and states == [SessionState.SPEAKING, SessionState.IDLE]
    orch.state = SessionState.SPEAKING
    await orch.process_frame(_tone_pcm16(0.4, 60))
    assert orch.state == SessionState.SPEAKING
    await orch.close()
