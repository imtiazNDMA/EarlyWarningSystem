"""The record of requests made to external sources, and what they cost."""

import dataclasses
import datetime as dt
import logging
from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ews.core.logging import current_run_id
from ews.cycles.events import SessionFactory
from ews.sources.models import ApiRequest
from ews.sources.quota import (
    QuotaExceededError,
    QuotaLimits,
    quota_status,
    refusal,
)

logger = logging.getLogger(__name__)


def weighted_calls(locations: int, variables: int, days: int) -> float:
    """Estimated Open-Meteo API calls for one request.

    An estimate, not the provider's count. Open-Meteo counts a location with more
    than 10 variables or more than two weeks as several calls, fractionally; its
    examples fit ``variables / 10`` times ``days / 14``, each at least 1. It does
    not say how a request for several locations is counted, so each location is
    counted as its own call: the conservative reading for a quota guard.
    """
    per_location = max(1.0, variables / 10) * max(1.0, days / 14)
    return locations * per_location


@dataclasses.dataclass(frozen=True)
class RequestShape:
    """What one request asks for, which decides what it costs."""

    locations: int
    variables: int
    days: int


class ApiRequestLog:
    """Writes one row per request attempt, each on a session of its own."""

    def __init__(
        self,
        open_session: SessionFactory,
        caller: str,
        limits: QuotaLimits | None = None,
    ) -> None:
        self._open_session = open_session
        self._caller = caller
        self._limits = limits

    async def check(self, source: str, cost: float) -> None:
        """Refuse a request that would take a quota window past its cap.

        Raises:
            QuotaExceededError: If the request must not be sent
        """
        if self._limits is None:
            return
        async with self._open_session() as session:
            status = await quota_status(session, dt.datetime.now(dt.UTC), self._limits)
        reason = refusal(
            status,
            cost,
            in_cycle=current_run_id() is not None,
            fraction=self._limits.warning_fraction,
        )
        if reason:
            raise QuotaExceededError(source, reason)

    async def record(self, row: ApiRequest) -> None:
        """Store the row; a failure is logged, never raised into the fetch."""
        row.caller = self._caller
        try:
            async with self._open_session() as session:
                session.add(row)
                await session.commit()
        except Exception:
            # Quota tracking must not stop ingestion
            logger.warning("Could not record a %s request", row.source, exc_info=True)


async def list_api_requests(session: AsyncSession, run_id: int) -> Sequence[ApiRequest]:
    """A run's request attempts, in the order they were made."""
    statement = (
        select(ApiRequest).where(ApiRequest.run_id == run_id).order_by(ApiRequest.id)
    )
    return (await session.scalars(statement)).all()
