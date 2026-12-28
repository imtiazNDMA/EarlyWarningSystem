"""Run a monitoring cycle and read the signals of the latest one."""

import asyncio
import dataclasses
import datetime as dt
import logging
from collections.abc import Callable, Sequence
from typing import Any, TypedDict, cast

import httpx
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ews.air_quality.service import ingest_all_air_quality
from ews.alerts.review import open_revision_notes
from ews.alerts.service import (
    Authored,
    Planned,
    Screened,
    apply_plan,
    evidence_for,
    plan_lifecycle,
)
from ews.alerts.text import write_alert_text
from ews.alerts.times import window
from ews.analyst.agent import analyse
from ews.analyst.assessment import HazardAssessment, assessed_signal
from ews.analyst.tools import Toolbox
from ews.core.db import create_engine, create_session_factory
from ews.core.logging import bound_run_id, configure_logging
from ews.core.metrics import CYCLE_SECONDS
from ews.core.settings import Settings, get_settings
from ews.cycles.events import RunEventLog, RunRecorder
from ews.cycles.models import HazardSignal, Run
from ews.districts.models import District
from ews.drafting.drafter import draft_alert
from ews.drafting.urdu import write_urdu
from ews.drafting.verifier import Facts
from ews.forecasts.service import ingest_all_forecasts
from ews.llm.gateway import LLMGateway, ModelAvailability
from ews.screening.quality import (
    Problem,
    check_coverage,
    check_days,
    check_duplicates,
)
from ews.screening.rules import LEVELS, DailyValue, HazardRule, Signal, screen
from ews.screening.thresholds import load_rules
from ews.sources.errors import SourceError
from ews.sources.models import SourceSnapshot
from ews.sources.open_meteo import SOURCE as FORECAST_SOURCE
from ews.sources.open_meteo import OpenMeteoForecastClient, parse_daily
from ews.sources.open_meteo_air_quality import SOURCE as AIR_QUALITY_SOURCE
from ews.sources.open_meteo_air_quality import OpenMeteoAirQualityClient
from ews.sources.open_meteo_air_quality import parse_daily as parse_air_quality_daily
from ews.sources.quota import QuotaLimits, quota_status
from ews.sources.usage import ApiRequestLog

logger = logging.getLogger(__name__)


class CycleAlreadyRunningError(Exception):
    """Another cycle is in progress; only one may run at a time."""


SIGNAL_METRIC_FIELDS = {
    "metric",
    "unit",
    "peak_value",
    "peak_date",
    "threshold",
    "days_over",
}


class CycleState(TypedDict, total=False):
    """How far a run has got; what the graph checkpoints after each node.

    The data a run works on (snapshots, screenings) stays out of the state: it
    lives in the run's database transaction, which a checkpoint cannot restore.
    """

    district_count: int
    signal_count: int
    analysed: int
    drafted: int
    urdu_written: int
    alert_actions: dict[str, int]


async def run_cycle(
    session: AsyncSession,
    client: OpenMeteoForecastClient,
    air_quality_client: OpenMeteoAirQualityClient,
    settings: Settings,
    trigger: str,
    events: RunEventLog,
    rules: Sequence[HazardRule] | None = None,
    gateway: LLMGateway | None = None,
    checkpointer: BaseCheckpointSaver[str] | None = None,
    *,
    shutdown: asyncio.Event | None = None,
) -> Run:
    """Fetch forecasts for every district, screen them and bring alerts up to date.

    The run is recorded whatever happens. If a source fails, nothing fetched
    during the run is kept and the run is marked failed with the reason, so the
    previous successful run's signals stay current. The run's event log is kept
    either way.

    Args:
        session: Session to write with; this function commits
        client: Forecast client
        air_quality_client: Air-quality client
        settings: Application settings
        trigger: What started the run, such as ``manual``
        events: Log the run records its steps in
        rules: Hazard rules; defaults to the packaged thresholds
        gateway: Model access for the analyst; without it alerts follow
            screening alone
        checkpointer: Where the graph saves its progress; defaults to memory
            that lasts as long as the run
        shutdown: Worker stop signal; interrupts graph work, not run bookkeeping

    Returns:
        The finished run, succeeded or failed

    Raises:
        CycleAlreadyRunningError: Another cycle is in progress; nothing is recorded
    """
    run = Run(trigger=trigger, status="running", started_at=dt.datetime.now(dt.UTC))
    session.add(run)
    try:
        await session.commit()
    except IntegrityError as error:
        await session.rollback()
        raise CycleAlreadyRunningError from error
    run_id = run.id
    recorder = events.for_run(run_id)
    cycle = _Cycle(
        session,
        client,
        air_quality_client,
        gateway,
        settings,
        run_id,
        rules or load_rules(),
        recorder,
    )

    with bound_run_id(run_id):
        deadline = asyncio.timeout(settings.cycle_timeout_minutes * 60)
        shutdown_deadline = asyncio.timeout(None)
        try:
            await recorder.emit("run_started", trigger=trigger)
            usage = await quota_status(
                session, dt.datetime.now(dt.UTC), QuotaLimits.from_settings(settings)
            )
            if usage.level != "ok":
                logger.warning(
                    "Starting run %s with source quota at %s", run_id, usage.level
                )
                await recorder.emit(
                    "quota_warning",
                    level=usage.level,
                    windows=[w.name for w in usage.windows if w.level != "ok"],
                )
            graph = cycle.graph(checkpointer or InMemorySaver())
            async with deadline, shutdown_deadline:
                # Let the initial and terminal commits finish without interruption.
                stop = (
                    asyncio.create_task(
                        _interrupt_on_shutdown(shutdown, shutdown_deadline)
                    )
                    if shutdown is not None
                    else None
                )
                try:
                    state = cast(
                        CycleState,
                        await graph.ainvoke(
                            {}, {"configurable": {"thread_id": str(run_id)}}
                        ),
                    )
                finally:
                    if stop is not None:
                        stop.cancel()
        except SourceError as error:
            await session.rollback()
            logger.exception("Run failed")
            await recorder.emit("error", message=str(error))
            return await _finish(session, recorder, run_id, "failed", error=str(error))
        except Exception as error:
            await session.rollback()
            # An upstream TimeoutError is not a cycle deadline.
            if isinstance(error, TimeoutError) and (
                shutdown_deadline.expired() or deadline.expired()
            ):
                message = (
                    "interrupted by worker shutdown"
                    if shutdown_deadline.expired()
                    else f"timed out after {settings.cycle_timeout_minutes:g} minutes"
                )
                logger.error("Run %s", message)
                await recorder.emit("error", message=message)
                return await _finish(session, recorder, run_id, "failed", error=message)
            # A bug, not an outage: record it so the run does not stay running
            # and block every later cycle, then let it surface
            logger.exception("Run failed unexpectedly")
            message = f"{type(error).__name__}: {error}"
            await recorder.emit("error", message=message)
            await _finish(session, recorder, run_id, "failed", error=message)
            raise

        return await _finish(
            session,
            recorder,
            run_id,
            "succeeded",
            district_count=state["district_count"],
            signal_count=state["signal_count"],
        )


async def _interrupt_on_shutdown(
    shutdown: asyncio.Event, deadline: asyncio.Timeout
) -> None:
    await shutdown.wait()
    deadline.reschedule(asyncio.get_running_loop().time())


class _Cycle:
    """One run's work, as the nodes of the monitoring graph.

    Ingest, screening and the alert lifecycle are plain code; the analyst, the
    drafter and the Urdu writer use the model.
    """

    def __init__(
        self,
        session: AsyncSession,
        client: OpenMeteoForecastClient,
        air_quality_client: OpenMeteoAirQualityClient,
        gateway: LLMGateway | None,
        settings: Settings,
        run_id: int,
        rules: Sequence[HazardRule],
        recorder: RunRecorder,
    ) -> None:
        self._session = session
        self._client = client
        self._air_quality_client = air_quality_client
        self._gateway = gateway
        self._settings = settings
        self._run_id = run_id
        self._rules = rules
        self._recorder = recorder
        self._snapshots: list[SourceSnapshot] = []
        self._air_snapshots: list[SourceSnapshot] = []
        self._districts: dict[str, District] = {}
        self._screenings: list[Screened] = []
        # By district and hazard: what the analyst concluded, and model wording
        self._assessments: dict[tuple[str, str], HazardAssessment] = {}
        self._authored: dict[tuple[str, str], Authored] = {}
        self._plan: list[Planned] | None = None
        self._availability: ModelAvailability | None = None

    def graph(
        self, checkpointer: BaseCheckpointSaver[str]
    ) -> CompiledStateGraph[CycleState, None, CycleState, CycleState]:
        """Ingest, screen, analyse what was flagged, then apply the lifecycle."""
        builder = StateGraph(CycleState)
        builder.add_node("ingest", self._ingest)
        builder.add_node("screen", self._screen)
        builder.add_node("analyse", self._analyse)
        builder.add_node("draft", self._draft)
        builder.add_node("write_urdu", self._write_urdu)
        builder.add_node("apply_lifecycle", self._apply_lifecycle)
        builder.add_edge(START, "ingest")
        builder.add_edge("ingest", "screen")
        builder.add_conditional_edges(
            "screen",
            self._after_screening,
            ["analyse", "write_urdu", "apply_lifecycle"],
        )
        builder.add_conditional_edges(
            "analyse", self._after_analysis, ["draft", "write_urdu", "apply_lifecycle"]
        )
        builder.add_edge("draft", "write_urdu")
        builder.add_edge("write_urdu", "apply_lifecycle")
        builder.add_edge("apply_lifecycle", END)
        return builder.compile(checkpointer=checkpointer)

    def _after_screening(self, state: CycleState) -> str:
        """Only a run with signals, a model and room to analyse visits the analyst."""
        wanted = (
            state["signal_count"] > 0
            and self._gateway is not None
            and self._settings.analyst_max_signals > 0
        )
        return "analyse" if wanted else self._before_applying(state)

    def _after_analysis(self, state: CycleState) -> str:
        """Only signals the analyst upheld have wording for the model to write."""
        upheld = any(a.supported for a in self._assessments.values())
        return "draft" if upheld else self._before_applying(state)

    def _before_applying(self, state: CycleState) -> str:
        """Only a run with signals and a model has alerts to put into Urdu."""
        wanted = state["signal_count"] > 0 and self._gateway is not None
        return "write_urdu" if wanted else "apply_lifecycle"

    async def _ingest(self, state: CycleState) -> CycleState:  # noqa: ARG002
        """Store a snapshot per district from each source."""
        settings = self._settings
        async with self._recorder.step("fetch_forecasts") as outcome:
            self._snapshots = await ingest_all_forecasts(
                self._session,
                self._client,
                settings.forecast_batch_size,
                settings.forecast_days,
            )
            outcome["snapshots"] = len(self._snapshots)
            await self._recorder.emit(
                "source_fetched", source=FORECAST_SOURCE, snapshots=len(self._snapshots)
            )

        try:
            async with self._recorder.step("fetch_air_quality") as outcome:
                self._air_snapshots = await self._ingest_air_quality()
                outcome["snapshots"] = len(self._air_snapshots)
                await self._recorder.emit(
                    "source_fetched",
                    source=AIR_QUALITY_SOURCE,
                    snapshots=len(self._air_snapshots),
                )
        except SourceError as error:
            logger.warning("Run continues without air quality: %s", error)
        return {"district_count": len(self._snapshots)}

    async def _ingest_air_quality(self) -> list[SourceSnapshot]:
        """Store an air-quality snapshot per district, or none of them on a failure."""
        savepoint = await self._session.begin_nested()
        try:
            snapshots = await ingest_all_air_quality(
                self._session,
                self._air_quality_client,
                self._settings.forecast_batch_size,
                self._settings.air_quality_forecast_days,
            )
        except SourceError:
            await savepoint.rollback()
            raise
        await savepoint.commit()
        return snapshots

    async def _screen(self, state: CycleState) -> CycleState:  # noqa: ARG002
        """Store a signal per threshold a district's values reached."""
        districts = await self._session.scalars(select(District))
        self._districts = {district.id: district for district in districts}
        air_metric = "pm2_5_mean_ug_m3"
        weather_rules = [rule for rule in self._rules if rule.metric != air_metric]
        air_quality_rules = [rule for rule in self._rules if rule.metric == air_metric]

        async with self._recorder.step("screen_weather") as outcome:
            await self._screen_source(
                self._snapshots,
                parse_daily,
                weather_rules,
                self._settings.forecast_days,
            )
            weather_signals = self._signal_count()
            outcome["signals"] = weather_signals

        if self._air_snapshots:
            async with self._recorder.step("screen_air_quality") as outcome:
                await self._screen_source(
                    self._air_snapshots,
                    parse_air_quality_daily,
                    air_quality_rules,
                    # The last day is normally incomplete, and is left out
                    self._settings.air_quality_forecast_days - 1,
                )
                outcome["signals"] = self._signal_count() - weather_signals
        else:
            await self._report_uncovered([], air_quality_rules)
        return {"signal_count": self._signal_count()}

    def _signal_count(self) -> int:
        return sum(len(screened.signals) for screened in self._screenings)

    async def _screen_source(
        self,
        snapshots: Sequence[SourceSnapshot],
        parse: Callable[[dict[str, Any]], Sequence[BaseModel]],
        rules: Sequence[HazardRule],
        expected_days: int,
    ) -> None:
        """Check each district's data, record what failed, and screen the rest."""
        covered = [snapshot.district_id for snapshot in snapshots]
        duplicated = set(check_duplicates(covered))
        await self._report_uncovered(covered, rules)
        screened: set[str] = set()
        for snapshot in snapshots:
            district_id = snapshot.district_id
            if district_id in screened:
                continue
            screened.add(district_id)
            days, problems = check_days(
                parse(snapshot.payload), [r.metric for r in rules], expected_days
            )
            if district_id in duplicated:
                problems.append(Problem("duplicate", None))
            insufficient = set()
            for rule in rules:
                checks = [p.check for p in problems if p.metric in (None, rule.metric)]
                if checks:
                    insufficient.add(rule.hazard)
                    await self._recorder.emit(
                        "data_quality",
                        district_id=district_id,
                        hazard=rule.hazard,
                        checks=checks,
                    )
            await self._screen_snapshot(
                snapshot,
                cast("Sequence[DailyValue]", days),
                rules,
                frozenset(insufficient),
            )

    async def _report_uncovered(
        self, covered: Sequence[str], rules: Sequence[HazardRule]
    ) -> None:
        """Record the districts a source gave nothing for."""
        for district_id in check_coverage(sorted(self._districts), covered):
            for rule in rules:
                await self._recorder.emit(
                    "data_quality",
                    district_id=district_id,
                    hazard=rule.hazard,
                    checks=["coverage"],
                )

    async def _screen_snapshot(
        self,
        snapshot: SourceSnapshot,
        days: Sequence[DailyValue],
        rules: Sequence[HazardRule],
        insufficient: frozenset[str],
    ) -> None:
        """Screen one district's snapshot and store what it raised."""
        province = self._districts[snapshot.district_id].province
        signals = screen(days, province, rules)
        for signal in signals:
            self._session.add(
                HazardSignal(
                    run_id=self._run_id,
                    district_id=snapshot.district_id,
                    snapshot_id=snapshot.id,
                    hazard=signal.hazard,
                    level=signal.level,
                    onset=signal.onset,
                    expires=signal.expires,
                    metrics=signal.model_dump(
                        mode="json", include=SIGNAL_METRIC_FIELDS
                    ),
                )
            )
            await self._recorder.emit(
                "signal_raised",
                district_id=snapshot.district_id,
                hazard=signal.hazard,
                level=signal.level,
                snapshot_id=snapshot.id,
            )
        self._screenings.append(
            Screened(
                snapshot.district_id,
                snapshot.id,
                days,
                signals,
                frozenset(rule.hazard for rule in rules),
                forecast_issued_at=snapshot.fetched_at,
                insufficient=insufficient,
            )
        )

    async def _analyse(self, state: CycleState) -> CycleState:  # noqa: ARG002
        """Have the analyst judge the most severe signals; alerts follow its view."""
        gateway = self._gateway
        if gateway is None:
            return {"analysed": 0}
        settings = self._settings
        # Most severe first, then a stable order
        flagged = sorted(
            (
                (index, signal)
                for index, screened in enumerate(self._screenings)
                for signal in screened.signals
            ),
            key=lambda item: (
                -LEVELS.index(item[1].level),
                self._screenings[item[0]].district_id,
                item[1].hazard,
            ),
        )
        chosen = flagged[: settings.analyst_max_signals]
        analysed = 0

        async with self._recorder.step("analyse_signals") as outcome:
            available = await self._model_availability(gateway)
            if not available.available:
                logger.warning("Analysis skipped: %s", available.message)
                await self._recorder.emit(
                    "analysis_skipped", reason="model unavailable", signals=len(flagged)
                )
                chosen = []
            elif len(flagged) > len(chosen):
                await self._recorder.emit(
                    "analysis_skipped",
                    reason="over the per-run limit",
                    signals=len(flagged) - len(chosen),
                )

            for index, signal in chosen:
                screened = self._screenings[index]
                analysis = await analyse(
                    gateway,
                    Toolbox(
                        self._session,
                        self._districts,
                        self._screenings,
                        screened.district_id,
                    ),
                    self._districts[screened.district_id],
                    signal,
                    (screened.days[0].date, screened.days[-1].date),
                    self._recorder,
                    max_steps=settings.analyst_max_steps,
                    time_budget_seconds=settings.analyst_time_budget_seconds,
                )
                if analysis.assessment is not None:
                    self._screenings[index] = _judged(
                        screened, signal, analysis.assessment
                    )
                    self._assessments[(screened.district_id, signal.hazard)] = (
                        analysis.assessment
                    )
                    analysed += 1
            outcome["analysed"] = analysed
        return {"analysed": analysed}

    async def _model_availability(self, gateway: LLMGateway) -> ModelAvailability:
        """Whether the model can serve calls, asked once per run."""
        if self._availability is None:
            self._availability = await gateway.availability(
                self._settings.health_check_timeout_seconds
            )
        return self._availability

    async def _planned(self) -> list[Planned]:
        """The lifecycle's decisions for this run, made once."""
        if self._plan is None:
            self._plan = await plan_lifecycle(self._session, self._screenings)
        return self._plan

    async def _draft(self, state: CycleState) -> CycleState:  # noqa: ARG002
        """Have the model word the new alerts the analyst assessed, and verify them."""
        gateway = self._gateway
        if gateway is None:
            return {"drafted": 0}
        drafted = held = 0
        # Drafts a reviewer sent back are redrafted with their note
        notes = await open_revision_notes(self._session)
        async with self._recorder.step("draft_alerts") as outcome:
            for planned in await self._planned():
                assessment = self._assessments.get(planned.key)
                signal = planned.signal
                if assessment is None or signal is None or not planned.needs_text:
                    continue
                district = self._districts[planned.screened.district_id]
                wording = await draft_alert(
                    gateway,
                    self._recorder,
                    {"district_id": district.id, "hazard": planned.hazard},
                    district.name_en,
                    district.province,
                    _facts(planned, signal),
                    assessment.urgency,
                    assessment.certainty,
                    max_revisions=self._settings.drafter_max_revisions,
                    reviewer_note=notes.get(planned.key),
                )
                if wording is not None:
                    self._authored[planned.key] = wording
                    drafted += 1
                    held += wording.held_reasons is not None
            outcome["drafted"] = drafted
            outcome["held"] = held
        return {"drafted": drafted}

    async def _write_urdu(self, state: CycleState) -> CycleState:  # noqa: ARG002
        """Have the model put the alerts about to be published into Urdu."""
        gateway = self._gateway
        # A held alert is not published, so it needs no Urdu
        new_alerts = [
            (planned, planned.signal)
            for planned in await self._planned()
            if planned.needs_text
            and planned.signal is not None
            and not (
                planned.key in self._authored
                and self._authored[planned.key].held_reasons is not None
            )
        ]
        if gateway is None or not new_alerts:
            return {"urdu_written": 0}
        written = 0

        async with self._recorder.step("write_urdu") as outcome:
            available = await self._model_availability(gateway)
            if not available.available:
                logger.warning("Urdu skipped: %s", available.message)
                await self._recorder.emit(
                    "urdu_skipped", reason="model unavailable", alerts=len(new_alerts)
                )
                new_alerts = []

            for planned, signal in new_alerts:
                district = self._districts[planned.screened.district_id]
                wording = self._authored.get(planned.key) or Authored(
                    write_alert_text(signal, district.name_en), "rules"
                )
                urdu = await write_urdu(
                    gateway,
                    self._recorder,
                    {"district_id": district.id, "hazard": planned.hazard},
                    wording.text,
                    _facts(planned, signal),
                    max_revisions=self._settings.drafter_max_revisions,
                )
                if urdu is not None:
                    self._authored[planned.key] = dataclasses.replace(
                        wording, urdu=urdu
                    )
                    written += 1
            outcome["written"] = written
            outcome["english_only"] = len(new_alerts) - written
        return {"urdu_written": written}

    async def _apply_lifecycle(self, state: CycleState) -> CycleState:  # noqa: ARG002
        """Issue, keep, replace or end alerts to match the screenings."""
        async with self._recorder.step("apply_alert_lifecycle") as outcome:
            actions = await apply_plan(
                self._session, self._run_id, await self._planned(), self._authored
            )
            outcome["actions"] = dict(actions)
        logger.info("Alert actions: %s", dict(actions))
        return {"alert_actions": {str(action): n for action, n in actions.items()}}


def _facts(planned: Planned, signal: Signal) -> Facts:
    """What the wording of a planned alert may say."""
    return Facts(
        hazard=planned.hazard,
        severity=signal.level,
        onset=signal.onset,
        expires=signal.expires,
        evidence=evidence_for(signal, planned.screened),
        times=(
            *window(signal.onset, signal.expires),
            *filter(None, [planned.screened.forecast_issued_at]),
        ),
    )


def _judged(
    screened: Screened, signal: Signal, assessment: HazardAssessment
) -> Screened:
    """A screening with one of its signals replaced by the analyst's view of it.

    A dismissed signal is dropped; its hazard stays assessed, so an alert that
    was active for it is ended.
    """
    judged = assessed_signal(signal, assessment)
    others = [other for other in screened.signals if other.hazard != signal.hazard]
    if judged is None:
        return dataclasses.replace(screened, signals=others)
    return dataclasses.replace(
        screened,
        signals=[*others, judged],
        judgements={
            **screened.judgements,
            signal.hazard: (assessment.urgency, assessment.certainty),
        },
    )


async def _finish(
    session: AsyncSession,
    recorder: RunRecorder,
    run_id: int,
    status: str,
    district_count: int = 0,
    signal_count: int = 0,
    error: str | None = None,
) -> Run:
    """Record how a run ended."""
    # Logged before the status is committed, so a reader that sees the run
    # finished can rely on its event log being complete
    await recorder.emit(
        "run_finished",
        status=status,
        district_count=district_count,
        signal_count=signal_count,
    )
    run = await session.get_one(Run, run_id)
    run.status = status
    run.finished_at = dt.datetime.now(dt.UTC)
    run.district_count = district_count
    run.signal_count = signal_count
    run.error = error
    await session.commit()
    CYCLE_SECONDS.labels(run.trigger, status).observe(
        (run.finished_at - run.started_at).total_seconds()
    )
    logger.info(
        "Run %s: %s districts, %s signals", status, district_count, signal_count
    )
    return run


async def list_runs(session: AsyncSession, limit: int) -> Sequence[Run]:
    """Runs, newest first."""
    statement = select(Run).order_by(Run.started_at.desc(), Run.id.desc()).limit(limit)
    return (await session.scalars(statement)).all()


async def latest_successful_run(session: AsyncSession) -> Run | None:
    """The most recent run that finished successfully."""
    statement = (
        select(Run)
        .where(Run.status == "succeeded")
        .order_by(Run.finished_at.desc())
        .limit(1)
    )
    return (await session.scalars(statement)).first()


async def signals_of(session: AsyncSession, run: Run) -> Sequence[HazardSignal]:
    """Signals raised by a run, in a stable order."""
    statement = (
        select(HazardSignal)
        .where(HazardSignal.run_id == run.id)
        .order_by(HazardSignal.district_id, HazardSignal.hazard)
    )
    return (await session.scalars(statement)).all()


async def _run_against_configured_database() -> None:
    """Run one cycle using the configured database and the real source."""
    settings = get_settings()
    engine = create_engine(settings.database_url)
    open_session = create_session_factory(engine)
    try:
        async with (
            httpx.AsyncClient(timeout=settings.source_timeout_seconds) as http,
            open_session() as session,
        ):
            requests = ApiRequestLog(
                open_session,
                caller="command",
                limits=QuotaLimits.from_settings(settings),
            )
            client = OpenMeteoForecastClient(
                http, settings.open_meteo_forecast_url, log=requests
            )
            air_quality_client = OpenMeteoAirQualityClient(
                http, settings.open_meteo_air_quality_url, log=requests
            )
            await run_cycle(
                session,
                client,
                air_quality_client,
                settings,
                trigger="command",
                events=RunEventLog(open_session),
                gateway=LLMGateway.from_settings(settings, http),
            )
    finally:
        await engine.dispose()


if __name__ == "__main__":
    configure_logging(get_settings().log_level)
    try:
        asyncio.run(_run_against_configured_database())
    except CycleAlreadyRunningError:
        raise SystemExit("Another cycle is running; try again when it ends.") from None
