"""Health endpoints for monitoring and container orchestration."""

import asyncio
import datetime as dt
import logging
from typing import Literal

from fastapi import APIRouter, Response, status
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from ews.api.dependencies import LLMGatewayDep, SessionDep, SettingsDep
from ews.cycles.schedule import cycle_stats
from ews.llm.gateway import LLMGateway

logger = logging.getLogger(__name__)

router = APIRouter(tags=["health"])


class CheckResult(BaseModel):
    """Outcome of one dependency check."""

    status: Literal["pass", "fail"]
    message: str


class LivenessResponse(BaseModel):
    status: Literal["alive"] = "alive"


class ReadinessResponse(BaseModel):
    status: Literal["ready", "not_ready"]


class CycleStatsOut(BaseModel):
    """How recent monitoring cycles went."""

    last_run_at: dt.datetime | None
    last_status: Literal["running", "succeeded", "failed"] | None
    last_success_at: dt.datetime | None
    failures_last_24h: int
    # No cycle has started for longer than the interval plus the timeout
    overdue: bool


class HealthResponse(BaseModel):
    """Overall status, the result of each check and recent cycle statistics."""

    status: Literal["healthy", "unhealthy"]
    checks: dict[str, CheckResult]
    # Absent when the database cannot be read
    cycles: CycleStatsOut | None = None


async def check_database(session: AsyncSession, timeout_seconds: float) -> CheckResult:
    """Check that the database answers a trivial query within the timeout."""
    try:
        async with asyncio.timeout(timeout_seconds):
            await session.execute(text("SELECT 1"))
    except TimeoutError:
        logger.warning("Database health check timed out after %ss", timeout_seconds)
        return CheckResult(status="fail", message="timed out")
    except Exception:
        # Connection failures surface as driver, OS or SQLAlchemy errors; any of
        # them means the database is not usable, which is what this check reports.
        logger.warning("Database health check failed", exc_info=True)
        return CheckResult(status="fail", message="unreachable")
    return CheckResult(status="pass", message="reachable")


async def check_llm(gateway: LLMGateway, timeout_seconds: float) -> CheckResult:
    """Check that the configured model can serve a call within the timeout."""
    availability = await gateway.availability(timeout_seconds)
    if not availability.available:
        logger.warning("LLM health check failed: %s", availability.message)
    return CheckResult(
        status="pass" if availability.available else "fail",
        message=availability.message,
    )


@router.get("/health/live")
async def liveness() -> LivenessResponse:
    """Confirm the API can serve requests without consulting dependencies."""
    return LivenessResponse()


@router.get(
    "/health/ready",
    responses={status.HTTP_503_SERVICE_UNAVAILABLE: {"model": ReadinessResponse}},
)
async def readiness(
    session: SessionDep, settings: SettingsDep, response: Response
) -> ReadinessResponse:
    """Confirm the API can reach its required database."""
    database = await check_database(session, settings.health_check_timeout_seconds)
    if database.status == "fail":
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return ReadinessResponse(status="not_ready")
    return ReadinessResponse(status="ready")


@router.get(
    "/health",
    responses={status.HTTP_503_SERVICE_UNAVAILABLE: {"model": HealthResponse}},
)
async def health(
    session: SessionDep,
    settings: SettingsDep,
    gateway: LLMGatewayDep,
    response: Response,
) -> HealthResponse:
    """Report whether the service and its dependencies are usable."""
    timeout = settings.health_check_timeout_seconds
    database, llm = await asyncio.gather(
        check_database(session, timeout), check_llm(gateway, timeout)
    )
    checks = {"database": database, "llm": llm}
    # Without a model, ingestion and screening still run, so only the database
    # decides the overall status
    healthy = database.status == "pass"
    if not healthy:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return HealthResponse(status="unhealthy", checks=checks)
    # An overdue schedule is reported, not counted against health: restarting
    # the API would not bring a stopped worker back
    stats = await cycle_stats(
        session,
        dt.datetime.now(dt.UTC),
        settings.cycle_interval_minutes,
        settings.cycle_timeout_minutes,
    )
    return HealthResponse(
        status="healthy",
        checks=checks,
        cycles=CycleStatsOut.model_validate(stats, from_attributes=True),
    )
