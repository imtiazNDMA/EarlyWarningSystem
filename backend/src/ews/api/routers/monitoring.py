"""Staff monitoring: a bounded overview of what the system can do right now.

Admin only (the monitoring blueprint). Every panel is worked out on its own, so
a model that cannot be reached, or a query that fails, shows as one unavailable
panel and leaves the others in view.
"""

import asyncio
import datetime as dt
import logging
from collections.abc import Awaitable, Callable
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from ews.api.dependencies import LLMGatewayDep, SessionDep, SettingsDep, require_role
from ews.api.routers.cycles import RunOut
from ews.api.routers.health import check_database, check_llm
from ews.auth.models import User
from ews.cycles.schedule import cycle_stats, next_cycle_at
from ews.cycles.service import list_runs

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/monitoring", tags=["monitoring"])
AdminDep = Annotated[User, Depends(require_role("admin"))]

# The overview lists at most this many runs
RECENT_RUNS = 10

# ok: working. failing: the latest attempt failed. stale: overdue.
# no_samples: nothing has happened yet to report. unavailable: could not be checked
PanelStatus = Literal["ok", "failing", "stale", "no_samples", "unavailable"]


class Panel(BaseModel):
    """One part of the system: its state, and a line saying why."""

    status: PanelStatus
    summary: str


class SchedulePanel(Panel):
    # 0 when scheduling is off
    interval_minutes: int
    next_run_at: dt.datetime | None
    overdue: bool


class CyclesPanel(Panel):
    last_run: RunOut | None
    last_success_at: dt.datetime | None
    failures_last_24h: int
    # Newest first, at most RECENT_RUNS
    recent: list[RunOut]


class MonitoringOverview(BaseModel):
    checked_at: dt.datetime
    api: Panel
    database: Panel
    model: Panel
    schedule: SchedulePanel | Panel
    cycles: CyclesPanel | Panel


def _unavailable(summary: str) -> Panel:
    return Panel(status="unavailable", summary=summary)


async def _panel[P: Panel](
    session: AsyncSession, name: str, read: Callable[[], Awaitable[P]]
) -> P | Panel:
    """A panel from ``read``, or an unavailable one if reading it fails."""
    try:
        return await read()
    except Exception:
        logger.warning("Monitoring panel %s failed", name, exc_info=True)
        await session.rollback()
        return _unavailable("Could not be read.")


@router.get("/overview")
async def overview(
    _admin: AdminDep,
    session: SessionDep,
    settings: SettingsDep,
    gateway: LLMGatewayDep,
) -> MonitoringOverview:
    """API, database, model, schedule and cycle states, each independently."""
    now = dt.datetime.now(dt.UTC)
    timeout = settings.health_check_timeout_seconds
    interval = settings.cycle_interval_minutes

    async def schedule() -> SchedulePanel:
        stats = await cycle_stats(
            session, now, interval, settings.cycle_timeout_minutes
        )
        if interval == 0:
            status, summary = "ok", "Scheduling is off; cycles run when triggered."
        elif stats.overdue:
            status, summary = "stale", "No cycle has started on schedule."
        else:
            status, summary = "ok", f"A cycle every {interval} minutes."
        return SchedulePanel(
            status=status,
            summary=summary,
            interval_minutes=interval,
            next_run_at=next_cycle_at(now, interval),
            overdue=stats.overdue,
        )

    async def cycles() -> CyclesPanel:
        stats = await cycle_stats(
            session, now, interval, settings.cycle_timeout_minutes
        )
        recent = [
            RunOut.model_validate(run) for run in await list_runs(session, RECENT_RUNS)
        ]
        last = recent[0] if recent else None
        if last is None:
            status, summary = "no_samples", "No cycle has run yet."
        elif last.status == "failed":
            status, summary = "failing", last.error or "The latest cycle failed."
        elif last.status == "running":
            status, summary = "ok", "A cycle is running."
        else:
            status, summary = "ok", "The latest cycle succeeded."
        return CyclesPanel(
            status=status,
            summary=summary,
            last_run=last,
            last_success_at=stats.last_success_at,
            failures_last_24h=stats.failures_last_24h,
            recent=recent,
        )

    async def database_panels() -> tuple[Panel, Panel, Panel]:
        database = await check_database(session, timeout)
        if database.status == "fail":
            down = _unavailable("The database cannot be read.")
            return _unavailable(database.message), down, down
        return (
            Panel(status="ok", summary=database.message),
            await _panel(session, "schedule", schedule),
            await _panel(session, "cycles", cycles),
        )

    # The model probe waits on the network, so it runs alongside the database reads
    llm, (database, schedule_panel, cycles_panel) = await asyncio.gather(
        check_llm(gateway, timeout), database_panels()
    )
    return MonitoringOverview(
        checked_at=now,
        api=Panel(status="ok", summary="Answering."),
        database=database,
        model=Panel(
            status="ok" if llm.status == "pass" else "unavailable",
            summary=llm.message,
        ),
        schedule=schedule_panel,
        cycles=cycles_panel,
    )
