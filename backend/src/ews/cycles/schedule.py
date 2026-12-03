"""When scheduled cycles run, and clearing up runs a dead process left behind."""

import dataclasses
import datetime as dt
from typing import Any, cast

from sqlalchemy import CursorResult, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ews.cycles.models import Run

_MIDNIGHT = dt.datetime(2000, 1, 1, tzinfo=dt.UTC)


def next_cycle_at(now: dt.datetime, interval_minutes: int) -> dt.datetime | None:
    """The first schedule boundary strictly after ``now``.

    Boundaries are counted from midnight UTC, so the API and the worker agree on
    the time without talking to each other.

    Args:
        now: An aware datetime
        interval_minutes: Minutes between cycles; 0 means scheduling is off

    Returns:
        The next boundary, or None when scheduling is off
    """
    if interval_minutes <= 0:
        return None
    interval = dt.timedelta(minutes=interval_minutes)
    elapsed = now - _MIDNIGHT
    return _MIDNIGHT + (elapsed // interval + 1) * interval


async def fail_interrupted_runs(
    session: AsyncSession, now: dt.datetime, timeout_minutes: float
) -> int:
    """Fail runs still marked running after the cycle timeout.

    A live cycle fails itself at the timeout, so a run still running past it
    belongs to a process that died. Until it is failed it blocks every new
    cycle, because only one run may be running.

    Returns:
        How many runs were failed
    """
    cutoff = now - dt.timedelta(minutes=timeout_minutes)
    result = cast(
        CursorResult[Any],
        await session.execute(
            update(Run)
            .where(Run.status == "running", Run.started_at < cutoff)
            .values(
                status="failed",
                finished_at=now,
                error="interrupted: the process running it stopped",
            )
        ),
    )
    await session.commit()
    return result.rowcount


@dataclasses.dataclass(frozen=True)
class CycleStats:
    """How recent cycles went, for health checks."""

    last_run_at: dt.datetime | None
    last_status: str | None
    last_success_at: dt.datetime | None
    failures_last_24h: int
    # Scheduling is on and no cycle has started for longer than one interval
    # plus the timeout; never true before the first run
    overdue: bool


async def cycle_stats(
    session: AsyncSession,
    now: dt.datetime,
    interval_minutes: int,
    timeout_minutes: float,
) -> CycleStats:
    """Summarise recent runs, whatever triggered them."""
    last = (
        await session.scalars(
            select(Run).order_by(Run.started_at.desc(), Run.id.desc()).limit(1)
        )
    ).first()
    last_success_at = await session.scalar(
        select(func.max(Run.finished_at)).where(Run.status == "succeeded")
    )
    failures = await session.scalar(
        select(func.count())
        .select_from(Run)
        .where(Run.status == "failed", Run.started_at >= now - dt.timedelta(days=1))
    )
    allowed = dt.timedelta(minutes=interval_minutes + timeout_minutes)
    return CycleStats(
        last_run_at=last.started_at if last else None,
        last_status=last.status if last else None,
        last_success_at=last_success_at,
        failures_last_24h=failures or 0,
        overdue=interval_minutes > 0
        and last is not None
        and last.started_at < now - allowed,
    )
