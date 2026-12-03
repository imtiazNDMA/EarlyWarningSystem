"""Estimated use of the source provider's quota, and the guard that enforces it."""

import dataclasses
import datetime as dt
from typing import Literal, cast

from sqlalchemy import ColumnElement, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ews.core.settings import Settings
from ews.sources.errors import SourceError
from ews.sources.models import ApiRequest

Level = Literal["ok", "warning", "exceeded"]
WindowName = Literal["minute", "hour", "day", "month"]
_ORDER: list[Level] = ["ok", "warning", "exceeded"]


@dataclasses.dataclass(frozen=True)
class QuotaLimits:
    """Weighted calls allowed per window, and where the warning level starts."""

    per_minute: float
    per_hour: float
    per_day: float
    per_month: float
    warning_fraction: float

    @classmethod
    def from_settings(cls, settings: Settings) -> "QuotaLimits":
        return cls(
            per_minute=settings.quota_per_minute,
            per_hour=settings.quota_per_hour,
            per_day=settings.quota_per_day,
            per_month=settings.quota_per_month,
            warning_fraction=settings.quota_warning_fraction,
        )


@dataclasses.dataclass(frozen=True)
class QuotaWindow:
    """Estimated calls used in one window against its limit."""

    name: WindowName
    used: float
    limit: float
    level: Level


@dataclasses.dataclass(frozen=True)
class QuotaStatus:
    """Every window, the worst level among them, and a month-end projection.

    All figures are estimates from ``api_requests``, not the provider's count.
    """

    windows: list[QuotaWindow]
    level: Level
    projected_month_end: float


def _level(used: float, limit: float, warning_fraction: float) -> Level:
    if used >= limit:
        return "exceeded"
    if used >= limit * warning_fraction:
        return "warning"
    return "ok"


async def quota_status(
    session: AsyncSession, now: dt.datetime, limits: QuotaLimits
) -> QuotaStatus:
    """Sum estimated calls over the rolling minute, hour and day, and this month.

    The month is the calendar month in UTC. The projection adds this month's use
    to the trailing seven days' daily average for each day left in the month.
    """
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    next_month = (month_start + dt.timedelta(days=32)).replace(day=1)
    week_ago = now - dt.timedelta(days=7)
    calls = ApiRequest.weighted_calls_estimate

    def since(start: dt.datetime) -> ColumnElement[float]:
        return func.coalesce(func.sum(calls).filter(ApiRequest.at > start), 0.0)

    row = (
        await session.execute(
            select(
                since(now - dt.timedelta(minutes=1)),
                since(now - dt.timedelta(hours=1)),
                since(now - dt.timedelta(days=1)),
                func.coalesce(
                    func.sum(calls).filter(ApiRequest.at >= month_start), 0.0
                ),
                since(week_ago),
            ).where(ApiRequest.at <= now, ApiRequest.at >= min(week_ago, month_start))
        )
    ).one()
    minute, hour, day, month, week = (float(value) for value in row)

    windows = [
        QuotaWindow(name, used, limit, _level(used, limit, limits.warning_fraction))
        for name, used, limit in cast(
            list[tuple[WindowName, float, float]],
            [
                ("minute", minute, limits.per_minute),
                ("hour", hour, limits.per_hour),
                ("day", day, limits.per_day),
                ("month", month, limits.per_month),
            ],
        )
    ]
    days_left = (next_month - now) / dt.timedelta(days=1)
    return QuotaStatus(
        windows=windows,
        level=max((window.level for window in windows), key=_ORDER.index),
        projected_month_end=month + week / 7 * days_left,
    )


class QuotaExceededError(SourceError):
    """A request was refused because it would take a quota window past its cap."""


def refusal(status: QuotaStatus, cost: float, in_cycle: bool, fraction: float) -> str:
    """Why a request costing ``cost`` must not be sent, or "" if it may.

    Outside a cycle the cap is the warning level, keeping the rest of each
    window for monitoring; a cycle may use its window up to the limit.
    """
    for window in status.windows:
        cap = window.limit if in_cycle else window.limit * fraction
        if window.used + cost > cap:
            return f"{window.name} quota: {window.used:g} + {cost:g} > {cap:g}"
    return ""
