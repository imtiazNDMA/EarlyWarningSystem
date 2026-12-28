"""The ordered event log of a run: written as the run proceeds, read as a stream."""

import asyncio
import datetime as dt
import logging
import re
import time
from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import asynccontextmanager
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ews.core.metrics import STAGE_SECONDS, observe_llm_call
from ews.cycles.models import LLMAttemptRecord, LLMCallRecord, Run, RunEvent
from ews.llm.gateway import CallOutcome, LLMCall, OnCall
from ews.sources.errors import SourceError

logger = logging.getLogger(__name__)

# Opens a session of its own, so an event is committed apart from the run's work
SessionFactory = Callable[[], AsyncSession]

EventType = Literal[
    "run_started",
    "step_started",
    "step_finished",
    "step_failed",
    "source_fetched",
    "signal_raised",
    "data_quality",
    "analysis_started",
    "tool_called",
    "tool_result",
    "assessment",
    "analysis_failed",
    "analysis_skipped",
    "draft_checked",
    "draft_failed",
    "alert_held",
    "urdu_checked",
    "urdu_failed",
    "urdu_skipped",
    "quota_warning",
    "error",
    "run_finished",
]


_SUBJECT = ("district_id", "hazard")
# What the public run feed may show of each event; anything else an event
# records (tool arguments and results, provider and model details, outcome keys
# added later) stays in the stored log, out of public view
PUBLIC_FIELDS: dict[str, tuple[str, ...]] = {
    "run_started": ("trigger",),
    "step_started": ("step",),
    "step_finished": (
        "step",
        "snapshots",
        "signals",
        "analysed",
        "drafted",
        "held",
        "written",
        "english_only",
        "actions",
    ),
    "step_failed": ("step", "error"),
    "source_fetched": ("source", "snapshots"),
    "signal_raised": (*_SUBJECT, "level", "snapshot_id"),
    "data_quality": (*_SUBJECT, "checks"),
    "analysis_started": (*_SUBJECT, "level"),
    "tool_called": (*_SUBJECT, "tool"),
    "tool_result": (*_SUBJECT, "tool", "ok"),
    "assessment": (
        *_SUBJECT,
        "decision",
        "severity",
        "urgency",
        "certainty",
        "onset",
        "expires",
        "reasoning",
        "evidence",
    ),
    "analysis_failed": (*_SUBJECT, "reason"),
    "analysis_skipped": ("reason", "signals"),
    "draft_checked": (*_SUBJECT, "attempt", "passed", "problems"),
    "draft_failed": (*_SUBJECT, "reason"),
    "alert_held": (*_SUBJECT, "reasons"),
    "urdu_checked": (*_SUBJECT, "attempt", "passed", "problems"),
    "urdu_failed": (*_SUBJECT, "reason", "problems"),
    "urdu_skipped": ("reason", "alerts"),
    "quota_warning": ("level", "windows"),
    "error": ("message",),
    "run_finished": ("status", "district_count", "signal_count"),
}


def public_payload(event_type: str, payload: dict[str, Any]) -> dict[str, Any]:
    """The allowlisted part of an event's payload, in allowlist order."""
    return {
        name: payload[name]
        for name in PUBLIC_FIELDS.get(event_type, ())
        if name in payload
    }


# What staff monitoring adds to the public view: durations, tool arguments and
# sizes, a failed tool's own error, and which model served. Never a successful
# tool's output, a prompt or model reasoning beyond the submitted assessment
PRIVATE_EXTRA_FIELDS: dict[str, tuple[str, ...]] = {
    "step_finished": ("duration_ms",),
    "step_failed": ("duration_ms",),
    "tool_called": ("arguments",),
    "tool_result": ("items", "snapshot_ids", "duration_ms"),
    "assessment": ("provider", "model", "prompt_version", "model_turns", "duration_ms"),
    "analysis_failed": ("duration_ms",),
}
# Argument names whose values are never shown, even to staff
_SECRET_NAME = re.compile(r"key|token|secret|password|authori[sz]ation|cookie", re.I)
REDACTED = "[redacted]"


def _redacted(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            name: REDACTED if _SECRET_NAME.search(str(name)) else _redacted(item)
            for name, item in value.items()
        }
    if isinstance(value, list):
        return [_redacted(item) for item in value]
    return value


def private_payload(event_type: str, payload: dict[str, Any]) -> dict[str, Any]:
    """The staff view of an event's payload: public fields and allowed extras."""
    shown = public_payload(event_type, payload)
    for name in PRIVATE_EXTRA_FIELDS.get(event_type, ()):
        if name in payload:
            shown[name] = (
                _redacted(payload[name]) if name == "arguments" else payload[name]
            )
    # A failed tool's result is its own error message, not data
    if (
        event_type == "tool_result"
        and payload.get("ok") is False
        and "result" in payload
    ):
        shown["error"] = payload["result"]
    return shown


class RunRecorder:
    """Appends events to one run's log, each committed as soon as it happens.

    A run does its work in a single transaction that is rolled back on failure.
    Events are written through other sessions so they outlive that rollback and
    are visible to readers while the run is still in progress.
    """

    def __init__(self, open_session: SessionFactory, run_id: int) -> None:
        self._open_session = open_session
        self._run_id = run_id
        self._seq = 0

    async def emit(self, event_type: EventType, **payload: Any) -> None:
        """Append one event to the log."""
        self._seq += 1
        async with self._open_session() as session:
            session.add(
                RunEvent(
                    run_id=self._run_id,
                    seq=self._seq,
                    at=dt.datetime.now(dt.UTC),
                    type=event_type,
                    payload=payload,
                )
            )
            await session.commit()

    def llm_calls(self, node: str, district_id: str) -> OnCall:
        """A callback that stores each model call made for a district."""

        async def record(call: LLMCall, outcome: CallOutcome) -> None:
            observe_llm_call(call, node, outcome)
            try:
                async with self._open_session() as session:
                    row = LLMCallRecord(
                        at=dt.datetime.now(dt.UTC),
                        run_id=self._run_id,
                        node=node,
                        district_id=district_id,
                        outcome=outcome,
                        **call.model_dump(exclude={"attempts"}),
                    )
                    session.add(row)
                    await session.flush()
                    session.add_all(
                        LLMAttemptRecord(call_id=row.id, **attempt.model_dump())
                        for attempt in call.attempts
                    )
                    await session.commit()
            except Exception:
                # Statistics must not stop a cycle
                logger.warning("Could not record a model call", exc_info=True)

        return record

    @asynccontextmanager
    async def step(self, name: str) -> AsyncIterator[dict[str, Any]]:
        """Log the start of a step and how it ended.

        Yields a dict; whatever the block puts in it is recorded when the step
        finishes. A failure is logged and re-raised. The log is public, so only
        a source's own account of its failure is recorded in full; any other
        error is recorded by type, since its message may describe internals.
        """
        await self.emit("step_started", step=name)
        outcome: dict[str, Any] = {}
        started = time.monotonic()
        try:
            yield outcome
        except SourceError as error:
            STAGE_SECONDS.labels(name, "failed").observe(time.monotonic() - started)
            await self.emit(
                "step_failed",
                step=name,
                error=str(error),
                duration_ms=elapsed_ms(started),
            )
            raise
        except Exception as error:
            STAGE_SECONDS.labels(name, "failed").observe(time.monotonic() - started)
            await self.emit(
                "step_failed",
                step=name,
                error=type(error).__name__,
                duration_ms=elapsed_ms(started),
            )
            raise
        STAGE_SECONDS.labels(name, "succeeded").observe(time.monotonic() - started)
        await self.emit(
            "step_finished", step=name, **outcome, duration_ms=elapsed_ms(started)
        )


def elapsed_ms(started: float) -> int:
    """Whole milliseconds since a ``time.monotonic()`` reading."""
    return round((time.monotonic() - started) * 1000)


class RunEventLog:
    """Hands out a recorder per run."""

    def __init__(self, open_session: SessionFactory) -> None:
        self._open_session = open_session

    def for_run(self, run_id: int) -> RunRecorder:
        return RunRecorder(self._open_session, run_id)


async def events_after(
    session: AsyncSession, run_id: int, after_seq: int
) -> Sequence[RunEvent]:
    """A run's events later than the given position, in order."""
    statement = (
        select(RunEvent)
        .where(RunEvent.run_id == run_id, RunEvent.seq > after_seq)
        .order_by(RunEvent.seq)
    )
    return (await session.scalars(statement)).all()


async def stream_events(
    open_session: SessionFactory,
    run_id: int,
    after_seq: int,
    poll_seconds: float,
    max_seconds: float,
) -> AsyncIterator[Sequence[RunEvent]]:
    """Yield a run's events in batches until the run has finished.

    A finished run is replayed in one batch. An active run yields a batch per
    poll, empty when nothing happened, so the caller can keep the connection
    alive. The stream also ends after ``max_seconds``, so a run that never
    finishes cannot hold a reader, and its polling, open for ever.
    """
    deadline = time.monotonic() + max_seconds
    while True:
        async with open_session() as session:
            # Status first: a run writes its last event before it is marked
            # finished, so a finished status means the events read next are all
            status = await session.scalar(select(Run.status).where(Run.id == run_id))
            events = await events_after(session, run_id, after_seq)
        yield events
        if events:
            after_seq = events[-1].seq
        if status != "running" or time.monotonic() >= deadline:
            return
        await asyncio.sleep(poll_seconds)
