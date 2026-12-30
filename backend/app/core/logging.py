"""Structured logging with sensitive-field redaction and correlation IDs."""

from __future__ import annotations

import logging
import re
from contextvars import ContextVar
from typing import Any

import structlog

correlation_id_ctx: ContextVar[str] = ContextVar("correlation_id", default="")

_SENSITIVE_KEY_PARTS = (
    "password",
    "secret",
    "token",
    "authorization",
    "cookie",
    "api_key",
    "apikey",
    "mfa",
    "totp",
    "signature",
    "credential",
    "otpauth",
    "private_key",
)

_BEARER_PATTERN = re.compile(r"(Bearer\s+)[A-Za-z0-9._~+/=-]+", re.IGNORECASE)
_VCH_KEY_PATTERN = re.compile(r"\bvch_[A-Za-z0-9_-]{12,}\b")


def redact_mapping(value: Any) -> Any:
    """Recursively redact secrets from structured dicts/lists/strings."""
    if isinstance(value, dict):
        cleaned: dict[str, Any] = {}
        for k, v in value.items():
            lower_k = str(k).lower()
            if any(part in lower_k for part in _SENSITIVE_KEY_PARTS):
                cleaned[k] = "[REDACTED]"
            else:
                cleaned[k] = redact_mapping(v)
        return cleaned
    if isinstance(value, list):
        return [redact_mapping(item) for item in value]
    if isinstance(value, str):
        text = _BEARER_PATTERN.sub(r"\1[REDACTED]", value)
        text = _VCH_KEY_PATTERN.sub("vch_[REDACTED]", text)
        return text
    return value


def _redact_processor(
    _logger: Any, _method_name: str, event_dict: dict[str, Any]
) -> dict[str, Any]:
    cid = correlation_id_ctx.get()
    if cid and "correlation_id" not in event_dict:
        event_dict["correlation_id"] = cid
    return redact_mapping(event_dict)  # type: ignore[return-value]


def configure_logging(log_level: str = "INFO") -> None:
    level = getattr(logging, log_level.upper(), logging.INFO)
    logging.basicConfig(format="%(message)s", level=level)
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.stdlib.add_log_level,
            structlog.stdlib.add_logger_name,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            _redact_processor,
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            structlog.processors.JSONRenderer(),
        ],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )


def get_logger(name: str = "vachaspati") -> structlog.stdlib.BoundLogger:
    return structlog.get_logger(name)
