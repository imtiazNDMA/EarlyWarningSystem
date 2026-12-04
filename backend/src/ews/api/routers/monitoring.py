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

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ews.api.dependencies import LLMGatewayDep, SessionDep, SettingsDep, require_role
from ews.api.routers.cycles import RunOut
from ews.api.routers.health import check_database, check_llm
from ews.auth.models import User
from ews.cycles.events import EventType, events_after, private_payload
from ews.cycles.models import Run, RunEvent
from ews.cycles.schedule import cycle_stats, next_cycle_at
from ews.cycles.service import list_runs
from ews.sources.models import SourceSnapshot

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


class SnapshotRef(BaseModel):
    """A forecast snapshot an event relied on."""

    snapshot_id: int
    # Null when no such snapshot is stored
    fetched_at: dt.datetime | None
    # Older than the forecast age limit when the event happened; null if unknown
    stale: bool | None


class CitedEvidence(BaseModel):
    snapshots: list[SnapshotRef]
    # The tool found nothing to return
    empty: bool


class TimelineEvent(BaseModel):
    seq: int
    at: dt.datetime
    type: EventType
    # The staff view: public fields plus durations, arguments and errors
    payload: dict[str, object]
    # For events that cite forecast snapshots; null for the rest
    evidence: CitedEvidence | None


class Stage(BaseModel):
    """One step of the cycle graph and what happened inside it."""

    name: str
    # incomplete: the log has no end for this step
    status: Literal["succeeded", "failed", "incomplete"]
    started_at: dt.datetime
    duration_ms: int | None
    events: list[TimelineEvent]


class RunTimeline(BaseModel):
    run: RunOut
    stages: list[Stage]
    # Events outside any step: the run starting, failing and finishing
    events: list[TimelineEvent]
    # Positions absent from the log, which numbers events from 1 without gaps
    missing_seqs: list[int]
    # No gaps, every step ended, and a finished run logged its end
    complete: bool


def _cited(event: RunEvent) -> list[int] | None:
    if event.type == "signal_raised" and "snapshot_id" in event.payload:
        return [int(event.payload["snapshot_id"])]
    if event.type == "tool_result" and "snapshot_ids" in event.payload:
        return [int(i) for i in event.payload["snapshot_ids"]]
    return None


@router.get("/runs/{run_id}/timeline")
async def run_timeline(
    run_id: int, _admin: AdminDep, session: SessionDep, settings: SettingsDep
) -> RunTimeline:
    """A run's log as stages, with tool outcomes, durations and cited evidence."""
    run = await session.get(Run, run_id)
    if run is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such run.")
    log = await events_after(session, run_id, 0)

    cited = {i for event in log for i in _cited(event) or []}
    fetched: dict[int, dt.datetime] = {}
    if cited:
        rows = await session.execute(
            select(SourceSnapshot.id, SourceSnapshot.fetched_at).where(
                SourceSnapshot.id.in_(cited)
            )
        )
        fetched = {snapshot_id: at for snapshot_id, at in rows}
    max_age = dt.timedelta(seconds=settings.forecast_max_age_seconds)

    def entry(event: RunEvent) -> TimelineEvent:
        ids = _cited(event)
        evidence = None
        if ids is not None:
            evidence = CitedEvidence(
                snapshots=[
                    SnapshotRef(
                        snapshot_id=i,
                        fetched_at=fetched.get(i),
                        stale=None
                        if i not in fetched
                        else event.at - fetched[i] > max_age,
                    )
                    for i in ids
                ],
                empty=event.payload.get("items") == 0,
            )
        return TimelineEvent(
            seq=event.seq,
            at=event.at,
            type=event.type,
            payload=private_payload(event.type, event.payload),
            evidence=evidence,
        )

    stages: list[Stage] = []
    outside: list[TimelineEvent] = []
    open_stage: Stage | None = None
    for event in log:
        item = entry(event)
        if event.type == "step_started":
            open_stage = Stage(
                name=str(event.payload.get("step")),
                status="incomplete",
                started_at=event.at,
                duration_ms=None,
                events=[item],
            )
            stages.append(open_stage)
        elif open_stage is not None:
            open_stage.events.append(item)
            if event.type in ("step_finished", "step_failed"):
                open_stage.status = (
                    "succeeded" if event.type == "step_finished" else "failed"
                )
                open_stage.duration_ms = event.payload.get("duration_ms")
                open_stage = None
        else:
            outside.append(item)

    seqs = [event.seq for event in log]
    missing = sorted(set(range(1, max(seqs, default=0) + 1)) - set(seqs))
    ended = run.status == "running" or any(e.type == "run_finished" for e in log)
    return RunTimeline(
        run=RunOut.model_validate(run),
        stages=stages,
        events=outside,
        missing_seqs=missing,
        complete=not missing
        and ended
        and all(stage.status != "incomplete" for stage in stages),
    )
