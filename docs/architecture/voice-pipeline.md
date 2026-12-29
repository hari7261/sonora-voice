# Real-Time Voice Pipeline Architecture — Vāchaspati AI

## 1. End-to-End Flow

```mermaid
sequenceDiagram
    participant Browser
    participant API as FastAPI Control Plane
    participant LK as LiveKit SFU
    participant VE as Voice Engine (Pipecat)
    participant OR as OpenRouter LLM (SSE)

    Browser->>API: POST /api/v1/agents/{id}/voice/session
    API->>API: Validate origin/session, quota, concurrency slot, reserve credits
    API-->>Browser: Short-lived LiveKit room JWT + sessionId
    Browser->>LK: Connect WebRTC (Opus mic track)
    LK->>VE: Audio frames (PCM16 normalized, bounded queue)
    VE->>VE: Silero VAD + end-of-turn silence detection
    VE->>VE: ASR (Sherpa-ONNX or Faster-Whisper)
    VE->>OR: Streaming chat completions
    OR-->>VE: Token deltas (sentence-chunked)
    VE->>VE: Incremental TTS (Kokoro ONNX / Sherpa-ONNX)
    VE-->>LK: Audio chunks
    LK-->>Browser: Real-time audio playback
    Note over Browser,VE: User speaks during playback → immediate barge-in cancellation
    VE->>API: POST /api/v1/voice/sessions/{id}/meter (internal token)
    VE->>API: POST /api/v1/voice/sessions/{id}/end (settles or refunds)
```

## 2. Streaming vs Chunked Reality (Honest Capabilities)

| Component | Provider | Native Streaming | Processing Mode |
|---|---|---|---|
| VAD | Silero VAD v5 (fallback: Energy RMS) | Yes | Frame-by-frame probability |
| ASR | Sherpa-ONNX Zipformer | Yes (online models) / No (offline) | Depends on mounted weights |
| ASR | Faster-Whisper | **No** | VAD-gated utterance chunks |
| LLM | OpenRouter | Yes | SSE token stream |
| TTS | Kokoro 82M ONNX | **No** | Sentence-level incremental chunks |
| TTS | Sherpa-ONNX VITS/Piper | **No** | Sentence-level incremental chunks |

## 3. Barge-In & Consistency
When VAD detects user speech probability ≥ 0.5 while the orchestrator is in `THINKING` or `SPEAKING`:
1. The active turn `asyncio.Task` is immediately cancelled.
2. Stale LLM token consumption and TTS chunk synthesis stop.
3. Only the actually spoken assistant prefix is appended to conversation history with `[interrupted]` marker.
4. `interruption_count` increments and is reported to FastAPI metering.

## 4. Safety & Backpressure
- Bounded `asyncio.Queue(maxsize=150)` drops frames under overload (`dropped_input_frames` metric).
- Utterance buffer capped at 30 seconds of PCM16 audio.
- Session duration hard-capped (`VOICE_SESSION_MAX_SECONDS`, default 900s).
- Raw audio is processed strictly in memory and **never persisted to disk or database by default**.
