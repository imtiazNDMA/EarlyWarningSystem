"""The scheduler: a process that runs a monitoring cycle at every schedule boundary.

Run with ``python -m ews.cycles.worker``. It shares the database with the API;
the one-running-cycle index keeps a scheduled cycle and a manual one apart.
"""

import asyncio
import datetime as dt
import logging

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from ews.core.db import create_engine, create_session_factory
from ews.core.logging import configure_logging
from ews.core.settings import Settings, get_settings
from ews.cycles.events import RunEventLog
from ews.cycles.models import Run
from ews.cycles.schedule import fail_interrupted_runs, next_cycle_at
from ews.cycles.service import CycleAlreadyRunningError, run_cycle
from ews.llm.gateway import LLMGateway
from ews.sources.open_meteo import OpenMeteoForecastClient
from ews.sources.open_meteo_air_quality import OpenMeteoAirQualityClient
from ews.sources.quota import QuotaLimits
from ews.sources.usage import ApiRequestLog

logger = logging.getLogger(__name__)


async def run_scheduled_cycle(
    session: AsyncSession,
    client: OpenMeteoForecastClient,
    air_quality_client: OpenMeteoAirQualityClient,
    settings: Settings,
    events: RunEventLog,
    gateway: LLMGateway | None,
    now: dt.datetime,
) -> Run | None:
    """Fail runs a dead process left behind, then run one scheduled cycle.

    Returns:
        The finished run, or None when another cycle was already running
    """
    interrupted = await fail_interrupted_runs(
        session, now, settings.cycle_timeout_minutes
    )
    if interrupted:
        logger.warning("Failed %s interrupted run(s)", interrupted)
    try:
        return await run_cycle(
            session,
            client,
            air_quality_client,
            settings,
            trigger="scheduled",
            events=events,
            gateway=gateway,
        )
    except CycleAlreadyRunningError:
        logger.info("Scheduled cycle skipped: another cycle is running")
        return None


async def _serve(settings: Settings) -> None:
    """Run cycles at every boundary until the process is stopped."""
    engine = create_engine(settings.database_url)
    open_session = create_session_factory(engine)
    try:
        async with httpx.AsyncClient(timeout=settings.source_timeout_seconds) as http:
            requests = ApiRequestLog(
                open_session,
                caller="worker",
                limits=QuotaLimits.from_settings(settings),
            )
            client = OpenMeteoForecastClient(
                http, settings.open_meteo_forecast_url, log=requests
            )
            air_quality_client = OpenMeteoAirQualityClient(
                http, settings.open_meteo_air_quality_url, log=requests
            )
            gateway = LLMGateway.from_settings(settings, http)
            while True:
                now = dt.datetime.now(dt.UTC)
                due = next_cycle_at(now, settings.cycle_interval_minutes)
                if due is None:
                    return
                logger.info("Next cycle at %s", due.isoformat())
                await asyncio.sleep((due - now).total_seconds())
                try:
                    async with open_session() as session:
                        await run_scheduled_cycle(
                            session,
                            client,
                            air_quality_client,
                            settings,
                            RunEventLog(open_session),
                            gateway,
                            dt.datetime.now(dt.UTC),
                        )
                except Exception:
                    # The run is already recorded as failed; keep the schedule
                    logger.exception("Scheduled cycle failed")
    finally:
        await engine.dispose()


if __name__ == "__main__":
    settings = get_settings()
    configure_logging(settings.log_level)
    if settings.cycle_interval_minutes == 0:
        logger.info("Scheduling is off (EWS_CYCLE_INTERVAL_MINUTES=0)")
    else:
        asyncio.run(_serve(settings))
