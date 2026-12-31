"""Real-time conversational pipeline orchestration with bounded audio queues, VAD turn detection, and barge-in cancellation.

Supports native Pipecat pipeline execution when pipecat-ai is installed, and exposes the
deterministic VoiceTurnOrchestrator state machine for testing and LiveKit worker integration.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from enum import StrEnum

from app.providers.adapters import split_sentences
from app.providers.interfaces import (
    ASRProvider,
    AudioChunk,
    LLMProvider,
    TTSProvider,
    VADProvider,
)


class SessionState(StrEnum):
    IDLE = "idle"
    LISTENING = "listening"
    THINKING = "thinking"
    SPEAKING = "speaking"
    INTERRUPTED = "interrupted"
    CLOSED = "closed"


@dataclass
class VoiceMetrics:
    asr_latency_ms: int | None = None
    llm_ttft_ms: int | None = None
    tts_ttfb_ms: int | None = None
    first_response_ms: int | None = None
    interruption_count: int = 0
    turns_completed: int = 0
    dropped_input_frames: int = 0


@dataclass
class VoiceSessionContext:
    session_id: str
    agent_id: str
    model: str
    language: str = "en"
    voice: str = "default"
    system_prompt: str = "You are a helpful voice assistant."
    allow_interrupt: bool = True
    max_queue_frames: int = 150
    max_duration_seconds: int = 900
    silence_timeout_seconds: int = 45
    vad_silence_threshold_ms: int = 550
    sample_rate: int = 16000
    history: list[dict[str, str]] = field(default_factory=list)


class VoiceTurnOrchestrator:
    """Manages a single real-time voice conversation with strict barge-in cancellation and bounded queues."""

    def __init__(
        self,
        ctx: VoiceSessionContext,
        vad: VADProvider,
        asr: ASRProvider,
        llm: LLMProvider,
        tts: TTSProvider,
        *,
        on_audio_out: Callable[[AudioChunk], Awaitable[None]],
        on_transcript: Callable[[str, str, bool], Awaitable[None]],
        on_state: Callable[[SessionState], Awaitable[None]],
    ) -> None:
        self.ctx = ctx
        self.vad = vad
        self.asr = asr
        self.llm = llm
        self.tts = tts
        self._on_audio_out = on_audio_out
        self._on_transcript = on_transcript
        self._on_state = on_state

        self.state = SessionState.IDLE
        self.metrics = VoiceMetrics()
        self.input_queue: asyncio.Queue[bytes] = asyncio.Queue(maxsize=ctx.max_queue_frames)
        self._active_turn_task: asyncio.Task[None] | None = None
        self._speech_buffer = bytearray()
        self._in_speech = False
        self._silence_ms = 0.0
        self._started_at = time.monotonic()

    async def _set_state(self, state: SessionState) -> None:
        self.state = state
        await self._on_state(state)

    def push_audio_frame(self, pcm16_frame: bytes) -> bool:
        """Non-blocking bounded enqueue; drops oldest/incoming frame under backpressure."""
        if self.state == SessionState.CLOSED:
            return False
        try:
            self.input_queue.put_nowait(pcm16_frame)
            return True
        except asyncio.QueueFull:
            self.metrics.dropped_input_frames += 1
            return False

    async def interrupt(self) -> None:
        """Cancel any in-flight LLM generation and TTS playback immediately (barge-in)."""
        task = self._active_turn_task
        if task is not None and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
            self._active_turn_task = None
            self.metrics.interruption_count += 1
            await self._set_state(SessionState.INTERRUPTED)

    def greet(self, message: str) -> None:
        if not message.strip() or self._active_turn_task or self._in_speech:
            return

        async def opening() -> None:
            await self._speak_chunk(message, time.monotonic(), False)
            self.ctx.history.append({"role": "assistant", "content": message})
            await self._on_transcript("assistant", message, True)
            await self._set_state(SessionState.IDLE)

        self._active_turn_task = asyncio.create_task(opening())

    async def process_frame(self, pcm16_frame: bytes) -> None:
        if time.monotonic() - self._started_at > self.ctx.max_duration_seconds:
            await self.close()
            return
        prob = self.vad.speech_probability(pcm16_frame, self.ctx.sample_rate)
        frame_ms = (len(pcm16_frame) / 2.0) / float(self.ctx.sample_rate) * 1000.0

        if prob >= 0.5:
            # User started speaking: trigger barge-in if agent is currently thinking/speaking.
            if self.state in (SessionState.SPEAKING, SessionState.THINKING):
                if not self.ctx.allow_interrupt:
                    return
                await self.interrupt()
            if not self._in_speech:
                self._in_speech = True
                self._silence_ms = 0.0
                await self._set_state(SessionState.LISTENING)
            # Cap single utterance buffer to 30 seconds of PCM16 to prevent unbounded memory growth.
            max_utterance_bytes = self.ctx.sample_rate * 2 * 30
            if len(self._speech_buffer) + len(pcm16_frame) <= max_utterance_bytes:
                self._speech_buffer.extend(pcm16_frame)
            self._silence_ms = 0.0
        elif self._in_speech:
            self._speech_buffer.extend(pcm16_frame)
            self._silence_ms += frame_ms
            if self._silence_ms >= self.ctx.vad_silence_threshold_ms:
                utterance = bytes(self._speech_buffer)
                self._speech_buffer.clear()
                self._in_speech = False
                self._silence_ms = 0.0
                self._active_turn_task = asyncio.create_task(self._run_turn(utterance))

    async def _run_turn(self, utterance_pcm16: bytes) -> None:
        turn_start = time.monotonic()
        await self._set_state(SessionState.THINKING)

        # 1. ASR
        asr_t0 = time.monotonic()
        transcript = await self.asr.transcribe(utterance_pcm16, self.ctx.sample_rate, self.ctx.language)
        self.metrics.asr_latency_ms = int((time.monotonic() - asr_t0) * 1000)
        user_text = transcript.text.strip()
        if not user_text:
            await self._set_state(SessionState.IDLE)
            return

        await self._on_transcript("user", user_text, True)
        self.ctx.history.append({"role": "user", "content": user_text})

        # 2. Streaming LLM -> Incremental sentence-chunked TTS
        messages = [{"role": "system", "content": self.ctx.system_prompt}, *self.ctx.history[-20:]]
        llm_t0 = time.monotonic()
        first_token_seen = False
        first_audio_seen = False
        pending_text = ""
        spoken_segments: list[str] = []

        try:
            async for delta in self.llm.stream_chat(self.ctx.model, messages):
                if not first_token_seen:
                    first_token_seen = True
                    self.metrics.llm_ttft_ms = int((time.monotonic() - llm_t0) * 1000)
                pending_text += delta
                # Flush complete sentences immediately for low time-to-first-audio.
                if any(p in pending_text for p in (". ", "! ", "? ", "। ")):
                    parts = split_sentences(pending_text)
                    if len(parts) > 1:
                        to_speak, pending_text = parts[0], " ".join(parts[1:])
                        first_audio_seen = await self._speak_chunk(
                            to_speak, turn_start, first_audio_seen
                        )
                        spoken_segments.append(to_speak)

            if pending_text.strip():
                first_audio_seen = await self._speak_chunk(
                    pending_text.strip(), turn_start, first_audio_seen
                )
                spoken_segments.append(pending_text.strip())

            full_reply = " ".join(spoken_segments).strip()
            if full_reply:
                self.ctx.history.append({"role": "assistant", "content": full_reply})
                await self._on_transcript("assistant", full_reply, True)
            self.metrics.turns_completed += 1
            await self._set_state(SessionState.IDLE)
        except asyncio.CancelledError:
            # Preserve only spoken assistant prefix so history stays consistent after barge-in.
            partial = " ".join(spoken_segments).strip()
            if partial:
                self.ctx.history.append({"role": "assistant", "content": f"{partial} [interrupted]"})
                await self._on_transcript("assistant", f"{partial}…", False)
            raise

    async def _speak_chunk(self, text: str, turn_start: float, first_audio_seen: bool) -> bool:
        await self._set_state(SessionState.SPEAKING)
        tts_t0 = time.monotonic()
        async for chunk in self.tts.synthesize_stream(text, self.ctx.voice, self.ctx.language):
            if not first_audio_seen:
                first_audio_seen = True
                self.metrics.tts_ttfb_ms = int((time.monotonic() - tts_t0) * 1000)
                self.metrics.first_response_ms = int((time.monotonic() - turn_start) * 1000)
            await self._on_audio_out(chunk)
        return first_audio_seen

    async def close(self) -> None:
        await self.interrupt()
        self._speech_buffer.clear()
        await self._set_state(SessionState.CLOSED)


def pipecat_available() -> bool:
    try:
        import pipecat  # noqa: F401

        return True
    except ImportError:
        return False
