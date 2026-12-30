"""Vachaspati AI — FastAPI Authoritative Control Plane Entrypoint."""

from __future__ import annotations

import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from app.admin.auth_router import router as admin_auth_router
from app.admin.router import router as admin_router
from app.agents.keys_router import router as keys_router
from app.agents.router import router as agents_router
from app.api.v1_router import router as v1_router
from app.auth.router import router as auth_router
from app.billing.router import router as billing_router
from app.core.config import get_settings
from app.core.exceptions import AppError, app_error_handler
from app.core.logging import configure_logging, correlation_id_ctx, get_logger
from app.core.metrics import HTTP_REQUEST_DURATION, HTTP_REQUESTS_TOTAL
from app.core.redis import close_redis, redis_ping
from app.core.security import verify_internal_token
from app.database.session import db_ping, dispose_engine
from app.knowledge.router import router as knowledge_router
from app.notifications.router import router as notifications_router
from app.providers.router import router as providers_router
from app.support.router import router as support_router
from app.usage.router import router as usage_router
from app.voice.router import router as voice_router

logger = get_logger(__name__)


def _setup_otel(app: FastAPI) -> None:
    settings = get_settings()
    if not settings.otel_exporter_otlp_endpoint:
        return
    try:
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

        FastAPIInstrumentor.instrument_app(app)
        logger.info("otel_instrumented", service=settings.otel_service_name)
    except Exception as exc:
        logger.warning("otel_instrumentation_skipped", error=str(exc))


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings = get_settings()
    configure_logging(settings.log_level)
    logger.info("control_plane_starting", env=settings.env)
    yield
    await close_redis()
    await dispose_engine()
    logger.info("control_plane_stopped")


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="Vāchaspati AI Control Plane",
        version="2.0.0",
        description="Multi-tenant real-time Voice & Speech AI Agent SaaS backend.",
        docs_url="/api/docs" if not settings.is_production else None,
        redoc_url="/api/redoc" if not settings.is_production else None,
        openapi_url="/api/openapi.json",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_allow_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "Authorization", "X-Correlation-Id", "X-Internal-Service-Token"],
        expose_headers=["X-Correlation-Id", "X-Request-Id"],
    )

    app.add_exception_handler(AppError, app_error_handler)  # type: ignore[arg-type]

    @app.middleware("http")
    async def observability_and_security_headers(request: Request, call_next) -> Response:
        cid = request.headers.get("x-correlation-id") or str(uuid.uuid4())
        tok = correlation_id_ctx.set(cid)
        started = time.monotonic()
        try:
            response: Response = await call_next(request)
        except Exception:
            logger.exception("unhandled_request_error", path=request.url.path, method=request.method)
            response = JSONResponse(
                {"error": "Internal server error", "correlation_id": cid},
                status_code=500,
                headers={"Cache-Control": "no-store"},
            )
        finally:
            elapsed = time.monotonic() - started
            correlation_id_ctx.reset(tok)

        route_obj = request.scope.get("route")
        route_label = getattr(route_obj, "path", request.url.path)
        HTTP_REQUESTS_TOTAL.labels(request.method, route_label, str(response.status_code)).inc()
        HTTP_REQUEST_DURATION.labels(request.method, route_label).observe(elapsed)

        response.headers.setdefault("X-Correlation-Id", cid)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        if settings.is_production:
            response.headers.setdefault(
                "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
            )
        return response

    # Health & Metrics
    @app.get("/health/live", tags=["ops"])
    async def health_live() -> JSONResponse:
        return JSONResponse({"status": "ok", "service": "vachaspati-control-plane", "version": "2.0.0"})

    @app.get("/health/ready", tags=["ops"])
    async def health_ready() -> JSONResponse:
        pg = await db_ping()
        rd = await redis_ping() if settings.redis_url else None
        ready = pg and (rd is not False)
        return JSONResponse(
            {
                "status": "ready" if ready else "degraded",
                "postgres": pg,
                "redis": rd if rd is not None else "not_configured",
                "openrouter_configured": bool(settings.openrouter_api_key),
                "livekit_configured": settings.livekit_configured,
                "voice_engine_configured": settings.voice_ready,
            },
            status_code=200 if ready else 503,
        )

    @app.get("/metrics", tags=["ops"])
    async def metrics(request: Request) -> Response:
        if settings.internal_service_token:
            supplied = request.headers.get("x-internal-service-token")
            if not verify_internal_token(supplied):
                return PlainTextResponse("Unauthorized", status_code=401)
        return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)

    # Register all authoritative control plane routers
    app.include_router(auth_router)
    app.include_router(agents_router)
    app.include_router(keys_router)
    app.include_router(usage_router)
    app.include_router(providers_router)
    app.include_router(billing_router)
    app.include_router(notifications_router)
    app.include_router(support_router)
    app.include_router(knowledge_router)
    app.include_router(voice_router)
    app.include_router(v1_router)
    app.include_router(admin_auth_router)
    app.include_router(admin_router)

    _setup_otel(app)
    return app


app = create_app()
