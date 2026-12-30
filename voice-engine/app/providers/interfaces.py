"""Provider-agnostic AI voice interfaces with explicit capability declarations."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from dataclasses import dataclass, field


class ProviderUnavailableError(RuntimeError):
    """Raised when a model's weights, package, or credentials are not configured."""


@dataclass(frozen=True)
class ProviderCapabilities:
    name: str
    supported_languages: tuple[str, ...]
    streaming_native: bool
    input_format: str
    output_format: str
    voices: tuple[str, ...] = ()
    internal_cost_per_unit_usd: float = 0.0
    timeout_seconds: float = 30.0
    extra: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class TranscriptResult:
    text: str
    language: str
    is_final: bool
    duration_seconds: float
    provider: str


@dataclass(frozen=True)
class AudioChunk:
    pcm16: bytes
    sample_rate: int
    channels: int = 1


class VADProvider(ABC):
    @property
    @abstractmethod
    def capabilities(self) -> ProviderCapabilities: ...

    @abstractmethod
    def speech_probability(self, pcm16_frame: bytes, sample_rate: int) -> float: ...


class ASRProvider(ABC):
    @property
    @abstractmethod
    def capabilities(self) -> ProviderCapabilities: ...

    @abstractmethod
    def is_available(self) -> bool: ...

    @abstractmethod
    async def transcribe(self, pcm16_audio: bytes, sample_rate: int, language: str = "en") -> TranscriptResult: ...


class TTSProvider(ABC):
    @property
    @abstractmethod
    def capabilities(self) -> ProviderCapabilities: ...

    @abstractmethod
    def is_available(self) -> bool: ...

    @abstractmethod
    def synthesize_stream(
        self, text: str, voice: str = "default", language: str = "en"
    ) -> AsyncIterator[AudioChunk]: ...


class LLMProvider(ABC):
    @property
    @abstractmethod
    def capabilities(self) -> ProviderCapabilities: ...

    @abstractmethod
    def is_available(self) -> bool: ...

    @abstractmethod
    def stream_chat(
        self, model: str, messages: list[dict[str, str]], max_tokens: int = 512
    ) -> AsyncIterator[str]: ...
