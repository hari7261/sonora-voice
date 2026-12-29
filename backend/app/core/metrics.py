"""Prometheus metrics definitions for the FastAPI control plane."""

from __future__ import annotations

from prometheus_client import Counter, Gauge, Histogram

HTTP_REQUESTS_TOTAL = Counter(
    "vachaspati_http_requests_total",
    "Total HTTP requests handled by the control plane",
    ["method", "route", "status"],
)

HTTP_REQUEST_DURATION = Histogram(
    "vachaspati_http_request_duration_seconds",
    "HTTP request latency in seconds",
    ["method", "route"],
    buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 15.0, 45.0),
)

CREDIT_RESERVATIONS_TOTAL = Counter(
    "vachaspati_credit_reservations_total",
    "Total credit reservations attempted",
    ["capability", "outcome"],
)

PAYMENT_WEBHOOKS_TOTAL = Counter(
    "vachaspati_payment_webhooks_total",
    "Total Razorpay payment webhooks processed",
    ["event", "outcome"],
)

ACTIVE_VOICE_SESSIONS = Gauge(
    "vachaspati_active_voice_sessions",
    "Active real-time voice sessions tracked by control plane",
)

PROVIDER_REQUEST_FAILURES = Counter(
    "vachaspati_provider_failures_total",
    "Provider call failures normalized by provider name",
    ["provider", "reason"],
)
