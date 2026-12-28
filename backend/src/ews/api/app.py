"""FastAPI application factory."""

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import func, select

from ews.alerts.models import Alert
from ews.api.prometheus import PrometheusClient
from ews.api.request_metrics import RequestMetricsMiddleware
from ews.api.routers import (
    air_quality,
    alerts,
    auth,
    cycles,
    districts,
    evals,
    forecasts,
    health,
    monitoring,
    review,
    traffic,
    usage,
)
from ews.core.db import create_engine, create_session_factory
from ews.core.logging import configure_logging
from ews.core.metrics import AlertStatusCollector, register_alerts, serve
from ews.core.settings import Settings, get_settings
from ews.llm.gateway import LLMGateway
from ews.sources.open_meteo import OpenMeteoForecastClient
from ews.sources.open_meteo_air_quality import OpenMeteoAirQualityClient
from ews.sources.quota import QuotaLimits
from ews.sources.usage import ApiRequestLog


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Open the database engine and HTTP client at start-up; close at shutdown."""
    settings: Settings = app.state.settings
    configure_logging(settings.log_level)

    engine = create_engine(settings.database_url)
    app.state.session_factory = create_session_factory(engine)
    http = httpx.AsyncClient(timeout=settings.source_timeout_seconds)
    requests = ApiRequestLog(
        app.state.session_factory,
        caller="api",
        limits=QuotaLimits.from_settings(settings),
    )
    app.state.forecast_client = OpenMeteoForecastClient(
        http, settings.open_meteo_forecast_url, log=requests
    )
    app.state.air_quality_client = OpenMeteoAirQualityClient(
        http, settings.open_meteo_air_quality_url, log=requests
    )
    # The gateway sets its own timeout on each request
    app.state.llm_gateway = LLMGateway.from_settings(settings, http)

    async def count_alerts() -> dict[str, int]:
        async with app.state.session_factory() as session:
            rows = await session.execute(
                select(Alert.status, func.count()).group_by(Alert.status)
            )
            return {status: count for status, count in rows}

    app.state.prometheus = (
        PrometheusClient(
            http, settings.prometheus_url, settings.health_check_timeout_seconds
        )
        if settings.prometheus_url
        else None
    )
    stop_counting = None
    if serve(settings.metrics_port):
        # Alerts are counted here alone, so the worker does not report them twice
        stop_counting = register_alerts(
            AlertStatusCollector(asyncio.get_running_loop(), count_alerts)
        )
    try:
        yield
    finally:
        if stop_counting is not None:
            stop_counting()
        await http.aclose()
        await engine.dispose()


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the application.

    Args:
        settings: Configuration to use; defaults to the environment's settings

    Returns:
        The configured application. Nothing connects to the database until the
        application starts.
    """
    app = FastAPI(title="Early Warning System API", lifespan=lifespan)
    app.state.settings = settings or get_settings()
    app.state.prometheus = None

    # The boundary GeoJSON is large and compresses well
    app.add_middleware(GZipMiddleware, minimum_size=1024)

    origins = app.state.settings.cors_allowed_origins
    if origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=origins,
            allow_credentials=True,
            allow_methods=["GET", "POST"],
            allow_headers=["Content-Type"],
        )

    @app.middleware("http")
    async def limit_body_size(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        # shortcut: trusts Content-Length, so a chunked upload is not capped here;
        # nginx's client_max_body_size is the second line, add it if bodies grow
        declared = request.headers.get("content-length", "")
        if declared.isdigit() and int(declared) > app.state.settings.max_request_bytes:
            return JSONResponse({"detail": "Request body too large"}, status_code=413)
        return await call_next(request)

    # Added last so it is outermost: it times every request, refused ones too
    app.add_middleware(RequestMetricsMiddleware)

    app.include_router(health.router, prefix="/api")
    app.include_router(districts.router, prefix="/api")
    app.include_router(forecasts.router, prefix="/api")
    app.include_router(air_quality.router, prefix="/api")
    app.include_router(cycles.router, prefix="/api")
    app.include_router(alerts.router, prefix="/api")
    app.include_router(auth.router, prefix="/api")
    app.include_router(review.router, prefix="/api")
    app.include_router(evals.router, prefix="/api")
    app.include_router(monitoring.router, prefix="/api")
    app.include_router(traffic.router, prefix="/api")
    app.include_router(usage.router, prefix="/api")
    return app
