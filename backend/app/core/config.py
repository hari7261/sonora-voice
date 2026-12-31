"""Typed application configuration using Pydantic Settings."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Environment
    env: Literal["development", "staging", "production", "test"] = "development"
    app_origin: str = "http://localhost:3000"
    allowed_origins: str = ""
    log_level: str = "INFO"

    # Database (Supabase PostgreSQL transaction pooler compatible)
    database_url: str = ""
    database_ssl_mode: Literal["require", "verify-full", "prefer", "disable"] = "require"
    database_pool_size: int = Field(default=10, ge=1, le=100)
    database_max_overflow: int = Field(default=10, ge=0, le=100)
    database_pool_timeout: int = Field(default=10, ge=1, le=60)
    database_schema: str = "vachaspati_private"
    database_statement_cache_size: int = 0  # Required for PgBouncer transaction pooling

    # Redis & Celery
    redis_url: str = ""
    celery_broker_url: str = ""
    celery_result_backend: str = ""

    # Auth & Security
    session_cookie_name: str = "vachaspati_session"
    admin_cookie_name: str = "vachaspati_admin_session"
    session_ttl_days: int = 7
    admin_session_ttl_hours: int = 4
    admin_mfa_encryption_key: str = ""
    internal_service_token: str = ""
    trust_proxy_headers: bool = False

    # OpenRouter
    openrouter_api_key: str = ""
    openrouter_default_model: str = "nvidia/nemotron-3.5-lightning:free"
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    openrouter_free_only: bool = False

    # Voice Engine / Legacy Sherpa worker
    sherpa_inference_url: str = ""
    sherpa_worker_secret: str = ""
    voice_engine_url: str = ""

    # LiveKit
    livekit_url: str = ""
    livekit_public_url: str = ""
    livekit_api_key: str = ""
    livekit_api_secret: str = ""
    voice_session_max_seconds: int = 900
    voice_token_ttl_seconds: int = 600

    # Razorpay
    razorpay_key_id: str = ""
    razorpay_key_secret: str = ""
    razorpay_webhook_secret: str = ""

    # Email (Resend)
    resend_api_key: str = ""
    mail_from: str = ""

    # Observability
    otel_exporter_otlp_endpoint: str = ""
    otel_service_name: str = "vachaspati-control-plane"
    metrics_enabled: bool = True

    @property
    def is_production(self) -> bool:
        return self.env == "production"

    @property
    def cookie_secure(self) -> bool:
        return self.is_production

    @property
    def cors_allow_origins(self) -> list[str]:
        origins: list[str] = []
        if self.app_origin:
            origins.append(self.app_origin.rstrip("/"))
        if self.allowed_origins:
            for item in self.allowed_origins.split(","):
                cleaned = item.strip().rstrip("/")
                if cleaned and cleaned not in origins:
                    origins.append(cleaned)
        if not self.is_production:
            for dev in ("http://localhost:3000", "http://127.0.0.1:3000"):
                if dev not in origins:
                    origins.append(dev)
        return origins

    @property
    def razorpay_configured(self) -> bool:
        return bool(self.razorpay_key_id and self.razorpay_key_secret and self.razorpay_webhook_secret)

    @property
    def email_configured(self) -> bool:
        return bool(self.resend_api_key and self.mail_from and self.app_origin)

    @property
    def voice_worker_url(self) -> str:
        return (self.voice_engine_url or self.sherpa_inference_url).rstrip("/")

    @property
    def voice_ready(self) -> bool:
        return bool(self.voice_worker_url and self.sherpa_worker_secret)

    @property
    def calls_configured(self) -> bool:
        return bool(self.livekit_configured and self.voice_worker_url and self.internal_service_token)

    @property
    def livekit_configured(self) -> bool:
        return bool(self.livekit_url and self.livekit_api_key and self.livekit_api_secret)

    @property
    def async_database_url(self) -> str:
        url = self.database_url.strip()
        if not url:
            return ""
        if url.startswith("postgres://"):
            url = "postgresql+asyncpg://" + url[len("postgres://") :]
        elif url.startswith("postgresql://"):
            url = "postgresql+asyncpg://" + url[len("postgresql://") :]
        # Strip libpq query params unsupported directly by asyncpg
        if "?" in url:
            base, query = url.split("?", 1)
            kept = [
                part
                for part in query.split("&")
                if part and not part.startswith(("sslmode=", "channel_binding=", "pgbouncer="))
            ]
            url = f"{base}?{'&'.join(kept)}" if kept else base
        return url


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
