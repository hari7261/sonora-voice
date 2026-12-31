"""LiveKit WebRTC room-worker connecting real audio tracks and data channels to VoiceTurnOrchestrator."""

from __future__ import annotations

import asyncio
import datetime as dt
import json
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

import httpx
from livekit import api as lk_api
from livekit import rtc

from app.config import VoiceSettings
from app.orchestration.pipeline import (
    SessionState,
    VoiceSessionContext,
    VoiceTurnOrchestrator,
)
from app.providers.interfaces import (
    ASRProvider,
    AudioChunk,
    LLMProvider,
    TTSProvider,
    VADProvider,
)


@dataclass(frozen=True)
class JoinRoomRequest:
    session_id: str
    agent_id: str
    room_name: str
    model: str
    language: str = "en"
    voice: str = "default"
    system_prompt: str = "You are a helpful voice assistant."
    max_duration_seconds: int = 900
    greeting: str = ""
    silence_ms: int | None = None
    interrupt: bool = True


def mint_agent_token(settings: VoiceSettings, room_name: str, session_id: str, ttl_seconds: int = 900) -> str:
    """Create a short-lived LiveKit token scoped strictly to one room for the AI agent participant."""
    if not settings.livekit_api_key or not settings.livekit_api_secret:
        raise RuntimeError("LiveKit API credentials are not configured")
    token = (
        lk_api.AccessToken(settings.livekit_api_key, settings.livekit_api_secret)
        .with_identity(f"agent_{session_id[:12]}")
        .with_name("Vachaspati Voice Agent")
        .with_ttl(dt.timedelta(seconds=ttl_seconds))
        .with_grants(
            lk_api.VideoGrants(
                room_join=True,
                room=room_name,
                can_publish=True,
                can_subscribe=True,
                can_publish_data=True,
            )
        )
    )
    return token.to_jwt()


class LiveKitSessionRunner:
    """Owns one LiveKit room connection lifecycle with bounded audio queues, barge-in, and metering."""

    def __init__(
        self,
        req: JoinRoomRequest,
        settings: VoiceSettings,
        vad: VADProvider,
        asr: ASRProvider,
        llm: LLMProvider,
        tts: TTSProvider,
        *,
        on_meter: Callable[[str, dict[str, object]], Awaitable[None]] | None = None,
        on_end: Callable[[str, dict[str, object]], Awaitable[None]] | None = None,
    ) -> None:
        self.req = req
        self.settings = settings
        self.room = rtc.Room()
        self._audio_source = rtc.AudioSource(sample_rate=24000, num_channels=1)
        self._on_meter = on_meter
        self._on_end = on_end
        self._started_at = time.monotonic()
        self._stop_event = asyncio.Event()
        self._stream_tasks: list[asyncio.Task[None]] = []
        self._consumer_task: asyncio.Task[None] | None = None

        ctx = VoiceSessionContext(
            session_id=req.session_id,
            agent_id=req.agent_id,
            model=req.model,
            language=req.language,
            voice=req.voice,
            system_prompt=req.system_prompt,
            max_queue_frames=settings.max_audio_queue_frames,
            max_duration_seconds=min(req.max_duration_seconds, settings.max_session_duration_seconds),
            silence_timeout_seconds=settings.silence_timeout_seconds,
            vad_silence_threshold_ms=req.silence_ms or settings.vad_silence_threshold_ms,
            allow_interrupt=req.interrupt,
            sample_rate=settings.target_sample_rate,
        )
        self.orchestrator = VoiceTurnOrchestrator(
            ctx,
            vad,
            asr,
            llm,
            tts,
            on_audio_out=self._publish_audio_chunk,
            on_transcript=self._publish_transcript,
            on_state=self._publish_state,
        )

    async def _publish_data(self, payload: dict[str, object]) -> None:
        if not self.room.isconnected():
            return
        try:
            await self.room.local_participant.publish_data(
                json.dumps(payload).encode("utf-8"),
                reliable=True,
            )
        except (RuntimeError, OSError) as exc:
            print(f"livekit_publish_data_failed session={self.req.session_id} err={exc}")

    async def _publish_audio_chunk(self, chunk: AudioChunk) -> None:
        if not chunk.pcm16:
            return
        samples_per_channel = len(chunk.pcm16) // (2 * chunk.channels)
        if samples_per_channel <= 0:
            return
        # Kokoro produces 24 kHz mono. Keep outgoing buffers short for barge-in.
        stride = max(1, chunk.sample_rate // 50) * 2 * chunk.channels
        for start in range(0, len(chunk.pcm16), stride):
            data = chunk.pcm16[start : start + stride]
            frame = rtc.AudioFrame(
                data=data, sample_rate=chunk.sample_rate, num_channels=chunk.channels,
                samples_per_channel=len(data) // (2 * chunk.channels),
            )
            await self._audio_source.capture_frame(frame)
        await self._audio_source.wait_for_playout()

    async def _publish_transcript(self, role: str, text: str, is_final: bool) -> None:
        await self._publish_data(
            {"type": "transcript", "role": role, "text": text, "isFinal": is_final}
        )

    async def _publish_state(self, state: SessionState) -> None:
        if state == SessionState.INTERRUPTED:
            self._audio_source.clear_queue()
        await self._publish_data({"type": "state", "state": state.value})

    async def handle_data_packet(self, raw: bytes) -> None:
        """Handle control messages from the browser participant (e.g., manual barge-in interrupt)."""
        try:
            msg = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return
        if isinstance(msg, dict) and msg.get("type") == "ready":
            self.orchestrator.greet(self.req.greeting)
        if isinstance(msg, dict) and msg.get("type") == "interrupt" and self.req.interrupt:
            await self.orchestrator.interrupt()

    async def _consume_audio_queue(self) -> None:
        last_meter = time.monotonic()
        while not self._stop_event.is_set():
            elapsed = time.monotonic() - self._started_at
            if elapsed >= self.orchestrator.ctx.max_duration_seconds:
                self._stop_event.set()
                break
            try:
                frame = await asyncio.wait_for(self.orchestrator.input_queue.get(), timeout=1.0)
                await self.orchestrator.process_frame(frame)
            except TimeoutError:
                pass
            if self._on_meter and (time.monotonic() - last_meter) >= 10.0:
                last_meter = time.monotonic()
                await self._on_meter(
                    self.req.session_id,
                    {
                        "duration_seconds": int(elapsed),
                        "interruption_count": self.orchestrator.metrics.interruption_count,
                        "asr_latency_ms": self.orchestrator.metrics.asr_latency_ms,
                        "llm_ttft_ms": self.orchestrator.metrics.llm_ttft_ms,
                        "tts_ttfb_ms": self.orchestrator.metrics.tts_ttfb_ms,
                        "first_response_ms": self.orchestrator.metrics.first_response_ms,
                        "worker_id": self.settings.worker_id,
                    },
                )

    async def _pump_remote_track(self, track: rtc.RemoteTrack) -> None:
        stream = rtc.AudioStream(track, sample_rate=self.settings.target_sample_rate, num_channels=1)
        try:
            async for event in stream:
                if self._stop_event.is_set():
                    break
                pcm_bytes = bytes(event.frame.data)
                self.orchestrator.push_audio_frame(pcm_bytes)
        finally:
            await stream.aclose()

    async def run(self) -> str:
        end_reason = "completed"
        failed = False
        token = mint_agent_token(
            self.settings,
            self.req.room_name,
            self.req.session_id,
            ttl_seconds=self.orchestrator.ctx.max_duration_seconds + 60,
        )

        @self.room.on("track_subscribed")
        def _on_track_subscribed(
            track: rtc.Track, _pub: rtc.RemoteTrackPublication, _participant: rtc.RemoteParticipant
        ) -> None:
            if track.kind == rtc.TrackKind.KIND_AUDIO:
                task = asyncio.create_task(self._pump_remote_track(track))  # type: ignore[arg-type]
                self._stream_tasks.append(task)

        @self.room.on("data_received")
        def _on_data_received(packet: rtc.DataPacket) -> None:
            asyncio.create_task(self.handle_data_packet(bytes(packet.data)))

        @self.room.on("participant_disconnected")
        def _participant_left(_participant: rtc.RemoteParticipant) -> None:
            self._stop_event.set()

        @self.room.on("disconnected")
        def _on_disconnected(*_args: object) -> None:
            self._stop_event.set()

        try:
            await self.room.connect(self.settings.livekit_url, token)
            local_track = rtc.LocalAudioTrack.create_audio_track("agent_voice", self._audio_source)
            options = rtc.TrackPublishOptions(source=rtc.TrackSource.SOURCE_MICROPHONE)
            await self.room.local_participant.publish_track(local_track, options)
            self._consumer_task = asyncio.create_task(self._consume_audio_queue())
            while not self._stop_event.is_set():
                if self._consumer_task.done():
                    await self._consumer_task
                    break
                if not self._stream_tasks and time.monotonic() - self._started_at > 30:
                    failed, end_reason = True, "join_timeout"
                    break
                await asyncio.sleep(0.25)
            if (time.monotonic() - self._started_at) >= self.orchestrator.ctx.max_duration_seconds:
                end_reason = "timeout"
        except Exception as exc:  # noqa: BLE001 - top-level room worker boundary must report failure to /end
            failed = True
            end_reason = f"worker_error:{type(exc).__name__}"
        finally:
            await self.stop()
            duration = int(max(0.0, time.monotonic() - self._started_at))
            if self._on_end:
                await self._on_end(
                    self.req.session_id,
                    {"end_reason": end_reason, "duration_seconds": duration, "failed": failed},
                )
        return end_reason

    async def stop(self) -> None:
        self._stop_event.set()
        for task in self._stream_tasks:
            task.cancel()
        if self._consumer_task is not None:
            self._consumer_task.cancel()
        await self.orchestrator.close()
        if self.room.isconnected():
            await self.room.disconnect()


async def post_control_plane(settings: VoiceSettings, path: str, payload: dict[str, object]) -> None:
    if not settings.control_plane_url or not settings.internal_service_token:
        return
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            await client.post(
                f"{settings.control_plane_url.rstrip('/')}{path}",
                headers={"X-Internal-Service-Token": settings.internal_service_token},
                json=payload,
            )
    except httpx.HTTPError as exc:
        print(f"control_plane_callback_failed path={path} err={exc}")
