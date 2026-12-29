"""Verified model registry documenting source, license, streaming support, hardware, and status."""

from __future__ import annotations

from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class ModelRegistryEntry:
    id: str
    capability: str  # vad | asr | tts | llm
    provider: str
    source: str
    license: str
    languages: tuple[str, ...]
    streaming_native: bool
    hardware_req: str
    approx_size_mb: int
    checksum_sha256: str | None
    deployment_status: str  # external_weights_required | api_configured | verified_local


MODEL_REGISTRY: tuple[ModelRegistryEntry, ...] = (
    ModelRegistryEntry(
        id="silero-vad-v5",
        capability="vad",
        provider="silero-vad",
        source="https://github.com/snakers4/silero-vad",
        license="MIT",
        languages=("multilingual",),
        streaming_native=True,
        hardware_req="CPU (1 core, <200 MB RAM)",
        approx_size_mb=2,
        checksum_sha256=None,
        deployment_status="external_weights_required",
    ),
    ModelRegistryEntry(
        id="sherpa-onnx-streaming-zipformer-en",
        capability="asr",
        provider="sherpa-onnx",
        source="https://github.com/k2-fsa/sherpa-onnx",
        license="Apache-2.0",
        languages=("en",),
        streaming_native=True,
        hardware_req="CPU (2+ cores, 1 GB RAM)",
        approx_size_mb=70,
        checksum_sha256=None,
        deployment_status="external_weights_required",
    ),
    ModelRegistryEntry(
        id="faster-whisper-small",
        capability="asr",
        provider="faster-whisper",
        source="https://github.com/SYSTRAN/faster-whisper",
        license="MIT",
        languages=("en", "hi", "multilingual"),
        streaming_native=False,  # Chunked incremental VAD-gated transcription
        hardware_req="CPU (4 cores int8, 2 GB RAM) or GPU (2 GB VRAM float16)",
        approx_size_mb=466,
        checksum_sha256=None,
        deployment_status="external_weights_required",
    ),
    ModelRegistryEntry(
        id="sherpa-onnx-piper-vits-en",
        capability="tts",
        provider="sherpa-onnx",
        source="https://github.com/k2-fsa/sherpa-onnx",
        license="MIT / model-card specific (verify voice license before commercial use)",
        languages=("en",),
        streaming_native=False,  # Sentence-level incremental synthesis
        hardware_req="CPU (2 cores, 1 GB RAM)",
        approx_size_mb=65,
        checksum_sha256=None,
        deployment_status="external_weights_required",
    ),
    ModelRegistryEntry(
        id="kokoro-82m-onnx",
        capability="tts",
        provider="kokoro-onnx",
        source="https://github.com/thewh1teagle/kokoro-onnx",
        license="Apache-2.0",
        languages=("en",),  # Only advertise languages explicitly verified in deployed model pack
        streaming_native=False,  # Chunked/sentence-level incremental synthesis
        hardware_req="CPU (4 cores, 2 GB RAM) or GPU (1 GB VRAM)",
        approx_size_mb=320,
        checksum_sha256=None,
        deployment_status="external_weights_required",
    ),
    ModelRegistryEntry(
        id="openrouter-llm-gateway",
        capability="llm",
        provider="openrouter",
        source="https://openrouter.ai/api/v1",
        license="Provider-specific per selected model",
        languages=("en", "hi", "multilingual"),
        streaming_native=True,
        hardware_req="External API (HTTPS)",
        approx_size_mb=0,
        checksum_sha256=None,
        deployment_status="api_configured",
    ),
)


def list_registry_dicts() -> list[dict[str, object]]:
    return [asdict(entry) for entry in MODEL_REGISTRY]
