"""Staff monitoring: a bounded overview of what the system can do right now.

Admin only (the monitoring blueprint). Every panel is worked out on its own, so
a model that cannot be reached, or a query that fails, shows as one unavailable
panel and leaves the others in view.
"""

import asyncio
import datetime as dt
import logging
from collections.abc import Awaitable, Callable, Sequence
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy import ColumnElement, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute

from ews.api.dependencies import LLMGatewayDep, SessionDep, SettingsDep, require_role
from ews.api.routers.cycles import RunOut
from ews.api.routers.health import check_database, check_llm
from ews.api.routers.usage import UsageOut
from ews.auth.models import User
from ews.cycles.events import EventType, events_after, private_payload
from ews.cycles.models import LLMAttemptRecord, LLMCallRecord, Run, RunEvent
from ews.cycles.schedule import cycle_stats, next_cycle_at
from ews.cycles.service import list_runs
from ews.llm.gateway import AttemptKind, AttemptOutcome, CallOutcome
from ews.sources.models import ApiRequest, SourceSnapshot
from ews.sources.quota import QuotaLimits, quota_status

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/monitoring", tags=["monitoring"])
AdminDep = Annotated[User, Depends(require_role("admin"))]

# The overview lists at most this many runs
RECENT_RUNS = 10

# Inference is reported over this much of the recent past
LLM_WINDOW_HOURS = 24
# The drill-down lists at most this many calls
RECENT_CALLS = 20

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


class AttemptOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    kind: AttemptKind
    outcome: AttemptOutcome
    status_code: int | None
    duration_ms: int
    prompt_tokens: int | None
    completion_tokens: int | None


class CallOut(BaseModel):
    id: int
    at: dt.datetime
    run_id: int
    node: str
    district_id: str
    provider: str
    model: str
    outcome: CallOutcome
    latency_ms: int
    slot_wait_ms: int | None
    attempts: list[AttemptOut]


async def _call_outs(
    session: AsyncSession, calls: Sequence[LLMCallRecord]
) -> list[CallOut]:
    """Calls with their attempts in order; nothing of the prompts or replies."""
    made: dict[int, list[AttemptOut]] = {call.id: [] for call in calls}
    for row in await session.scalars(
        select(LLMAttemptRecord)
        .where(LLMAttemptRecord.call_id.in_(made))
        .order_by(LLMAttemptRecord.id)
    ):
        made[row.call_id].append(AttemptOut.model_validate(row))
    return [
        CallOut(
            id=call.id,
            at=call.at,
            run_id=call.run_id,
            node=call.node,
            district_id=call.district_id,
            provider=call.provider,
            model=call.model,
            outcome=call.outcome,
            latency_ms=call.latency_ms,
            slot_wait_ms=call.slot_wait_ms,
            attempts=made[call.id],
        )
        for call in calls
    ]


class LLMReport(BaseModel):
    """Inference over the window. Rates are averages across the whole window,
    idle time included; they are not the model's decoding speed."""

    status: Literal["ok", "no_samples"]
    checked_at: dt.datetime
    window_hours: int
    calls: int
    failed_calls: int
    attempts: int
    failed_attempts: int
    retries: int
    repairs: int
    # Attempts whose output token count the provider reported
    attempts_with_usage: int
    # Known output tokens only; null when no attempt reported any
    output_tokens: int | None
    attempts_per_second: float
    output_tokens_per_second: float | None
    # 95th percentiles; null without samples
    p95_latency_ms: float | None
    p95_slot_wait_ms: float | None
    # Newest first, at most RECENT_CALLS
    recent: list[CallOut]


def _p95(
    column: InstrumentedAttribute[int] | InstrumentedAttribute[int | None],
) -> ColumnElement[float]:
    return func.percentile_cont(0.95).within_group(column)


@router.get("/llm")
async def llm_report(_admin: AdminDep, session: SessionDep) -> LLMReport:
    """Model calls and the requests behind them over the last day."""
    now = dt.datetime.now(dt.UTC)
    window = dt.timedelta(hours=LLM_WINDOW_HOURS)
    recent_enough = LLMCallRecord.at >= now - window

    calls = (
        await session.execute(
            select(
                func.count().label("total"),
                func.count().filter(LLMCallRecord.outcome != "ok").label("failed"),
                _p95(LLMCallRecord.latency_ms).label("latency"),
                _p95(LLMCallRecord.slot_wait_ms).label("slot_wait"),
            ).where(recent_enough)
        )
    ).one()
    attempt = LLMAttemptRecord
    attempts = (
        await session.execute(
            select(
                func.count().label("total"),
                func.count().filter(attempt.outcome != "ok").label("failed"),
                func.count().filter(attempt.kind == "retry").label("retries"),
                func.count().filter(attempt.kind == "repair").label("repairs"),
                func.count(attempt.completion_tokens).label("with_usage"),
                func.sum(attempt.completion_tokens).label("output_tokens"),
            )
            .join(LLMCallRecord, LLMCallRecord.id == attempt.call_id)
            .where(recent_enough)
        )
    ).one()
    recent = (
        await session.scalars(
            select(LLMCallRecord)
            .where(recent_enough)
            .order_by(LLMCallRecord.id.desc())
            .limit(RECENT_CALLS)
        )
    ).all()

    seconds = window.total_seconds()
    tokens = attempts.output_tokens
    return LLMReport(
        status="ok" if calls.total else "no_samples",
        checked_at=now,
        window_hours=LLM_WINDOW_HOURS,
        calls=calls.total,
        failed_calls=calls.failed,
        attempts=attempts.total,
        failed_attempts=attempts.failed,
        retries=attempts.retries,
        repairs=attempts.repairs,
        attempts_with_usage=attempts.with_usage,
        output_tokens=tokens,
        attempts_per_second=attempts.total / seconds,
        output_tokens_per_second=None if tokens is None else tokens / seconds,
        p95_latency_ms=calls.latency,
        p95_slot_wait_ms=calls.slot_wait,
        recent=await _call_outs(session, recent),
    )


class RequestOut(BaseModel):
    """One physical attempt at a source request."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    at: dt.datetime
    source: str
    endpoint: str
    caller: str
    run_id: int | None
    attempt: int
    location_count: int
    outcome: str
    status_code: int | None
    latency_ms: int
    response_bytes: int | None
    weighted_calls_estimate: float
    error: str | None


class ProviderReport(BaseModel):
    """Source requests over the window. Rates are averages across the whole
    window, idle time included. Quota figures are estimates from our own request
    log; the provider reports no count, so confirmed use is null, not zero."""

    status: Literal["ok", "no_samples"]
    checked_at: dt.datetime
    window_hours: int
    # Physical attempts, and the logical requests they were made for
    attempts: int
    operations: int
    retries: int
    failed_attempts: int
    # Attempts that timed out or never connected
    network_errors: int
    rate_limited: int
    server_errors: int
    estimated_weighted_calls: float
    confirmed_weighted_calls: float | None
    # Attempts that recorded a response size; the rest are unknown, not empty
    attempts_with_bytes: int
    response_bytes: int | None
    bytes_per_second: float | None
    quota: UsageOut
    # Newest first, at most RECENT_CALLS
    recent: list[RequestOut]


@router.get("/providers")
async def provider_report(
    _admin: AdminDep, session: SessionDep, settings: SettingsDep
) -> ProviderReport:
    """Source request attempts, retries and quota use over the last day."""
    now = dt.datetime.now(dt.UTC)
    window = dt.timedelta(hours=LLM_WINDOW_HOURS)
    recent_enough = ApiRequest.at >= now - window
    request = ApiRequest

    totals = (
        await session.execute(
            select(
                func.count().label("attempts"),
                func.count().filter(request.attempt == 1).label("operations"),
                func.count().filter(request.outcome != "ok").label("failed"),
                func.count()
                .filter(request.outcome == "network_error")
                .label("network"),
                func.count().filter(request.status_code == 429).label("limited"),
                func.count().filter(request.status_code >= 500).label("server"),
                func.coalesce(func.sum(request.weighted_calls_estimate), 0.0).label(
                    "estimate"
                ),
                func.count(request.response_bytes).label("with_bytes"),
                func.sum(request.response_bytes).label("bytes"),
            ).where(recent_enough)
        )
    ).one()
    recent = (
        await session.scalars(
            select(request)
            .where(recent_enough)
            .order_by(request.id.desc())
            .limit(RECENT_CALLS)
        )
    ).all()
    quota = await quota_status(session, now, QuotaLimits.from_settings(settings))

    return ProviderReport(
        status="ok" if totals.attempts else "no_samples",
        checked_at=now,
        window_hours=LLM_WINDOW_HOURS,
        attempts=totals.attempts,
        operations=totals.operations,
        retries=totals.attempts - totals.operations,
        failed_attempts=totals.failed,
        network_errors=totals.network,
        rate_limited=totals.limited,
        server_errors=totals.server,
        estimated_weighted_calls=totals.estimate,
        confirmed_weighted_calls=None,
        attempts_with_bytes=totals.with_bytes,
        response_bytes=totals.bytes,
        bytes_per_second=(
            None if totals.bytes is None else totals.bytes / window.total_seconds()
        ),
        quota=UsageOut.model_validate(quota),
        recent=[RequestOut.model_validate(row) for row in recent],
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
    # Model calls made in this step, oldest first; a district's retried and
    # repaired calls follow one another. Empty for steps that use no model
    calls: list[CallOut] = []
    # Districts whose log shows a model reply but whose call was never stored:
    # missing telemetry, as opposed to a step that made no call
    unrecorded_districts: list[str] = []


class RunTimeline(BaseModel):
    run: RunOut
    stages: list[Stage]
    # Events outside any step: the run starting, failing and finishing
    events: list[TimelineEvent]
    # Positions absent from the log, which numbers events from 1 without gaps
    missing_seqs: list[int]
    # No gaps, every step ended, and a finished run logged its end
    complete: bool


# The call node each model-using step records under
STEP_NODE = {
    "analyse_signals": "analyse",
    "draft_alerts": "draft",
    "write_urdu": "write_urdu",
}
# Events that can only follow a model reply
MODEL_REPLY_EVENTS = {"assessment", "draft_checked", "urdu_checked"}


def _cited(event: RunEvent) -> list[int] | None:
    if event.type == "signal_raised" and "snapshot_id" in event.payload:
        return [int(event.payload["snapshot_id"])]
    if event.type == "tool_result" and "snapshot_ids" in event.payload:
        return [int(i) for i in event.payload["snapshot_ids"]]
    return None


async def _attach_calls(
    session: AsyncSession, run_id: int, stages: list[Stage]
) -> None:
    """Put each model step's stored calls on its stage, and flag the unrecorded."""
    stored = await session.scalars(
        select(LLMCallRecord)
        .where(LLMCallRecord.run_id == run_id)
        .order_by(LLMCallRecord.id)
    )
    calls = await _call_outs(session, stored.all())
    for stage in stages:
        node = STEP_NODE.get(stage.name)
        if node is None:
            continue
        stage.calls = [call for call in calls if call.node == node]
        recorded = {call.district_id for call in stage.calls}
        replied = {
            str(event.payload["district_id"])
            for event in stage.events
            if event.type in MODEL_REPLY_EVENTS and "district_id" in event.payload
        }
        stage.unrecorded_districts = sorted(replied - recorded)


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

    await _attach_calls(session, run_id, stages)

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
