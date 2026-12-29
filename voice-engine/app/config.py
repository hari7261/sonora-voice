"""Voice engine runtime configuration."""

from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class VoiceSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(".env", "../.env"), extra="ignore", case_sensitive=False)

    port: int = 8080
    log_level: str = "INFO"
    worker_id: str = "voice-engine-1"

    # Security
    sherpa_worker_secret: str = ""
    internal_service_token: str = ""
    control_plane_url: str = "http://backend:8000"

    # LiveKit
    livekit_url: str = ""
    livekit_api_key: str = ""
    livekit_api_secret: str = ""

    # OpenRouter
    openrouter_api_key: str = ""
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    openrouter_default_model: str = "nvidia/nemotron-3.5-lightning:free"

    # Local Model Paths (never auto-downloaded without operator configuration)
    whisper_model_path: str = ""
    whisper_device: str = "cpu"
    whisper_compute_type: str = "int8"
    sherpa_asr_config_json: str = ""
    sherpa_tts_config_json: str = ""
    sherpa_voices_json: str = '{"default": 0}'
    kokoro_model_path: str = ""
    kokoro_voices_path: str = ""

    # Bounded Queue & Session Safety Limits
    max_audio_queue_frames: int = 150
    max_session_duration_seconds: int = 900
    silence_timeout_seconds: int = 45
    vad_silence_threshold_ms: int = 550
    max_concurrent_sessions: int = 16
    target_sample_rate: int = 16000


@lru_cache(maxsize=1)
def get_voice_settings() -> VoiceSettings:
    return VoiceSettings()
