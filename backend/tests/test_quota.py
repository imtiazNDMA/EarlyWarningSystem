"""Tests for quota tracking against the source provider's limits."""

import datetime as dt

import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from ews.core.logging import bound_run_id
from ews.cycles.events import SessionFactory
from ews.cycles.models import Run
from ews.sources.models import ApiRequest
from ews.sources.open_meteo import OpenMeteoForecastClient
from ews.sources.quota import QuotaExceededError, QuotaLimits, quota_status
from ews.sources.usage import ApiRequestLog
from tests.conftest import ADMIN_TOKEN, NO_WAIT, RECORDED_FORECAST
from tests.test_run_events import events_of

ADMIN = {"X-Admin-Token": ADMIN_TOKEN}

NOW = dt.datetime(2026, 12, 10, 12, 0, tzinfo=dt.UTC)
SMALL = QuotaLimits(
    per_minute=10, per_hour=100, per_day=1000, per_month=10000, warning_fraction=0.8
)


async def spent(session: AsyncSession, at: dt.datetime, calls: float) -> None:
    """A recorded request that cost ``calls`` weighted calls."""
    session.add(
        ApiRequest(
            at=at,
            source="open-meteo-forecast",
            endpoint="https://weather.test",
            caller="test",
            attempt=1,
            location_count=1,
            variable_count=9,
            days=7,
            weighted_calls_estimate=calls,
            outcome="ok",
            status_code=200,
            latency_ms=1,
        )
    )
    await session.commit()


class TestQuotaStatus:
    async def test_sums_each_window(self, db_session: AsyncSession) -> None:
        await spent(db_session, NOW - dt.timedelta(seconds=30), 5)
        await spent(db_session, NOW - dt.timedelta(minutes=30), 20)
        await spent(db_session, NOW - dt.timedelta(hours=5), 100)
        await spent(db_session, dt.datetime(2026, 12, 1, tzinfo=dt.UTC), 1000)
        # Last month: outside every window
        await spent(db_session, dt.datetime(2026, 11, 30, 23, 59, tzinfo=dt.UTC), 999)

        status = await quota_status(db_session, NOW, SMALL)

        used = {window.name: window.used for window in status.windows}
        assert used == {"minute": 5, "hour": 25, "day": 125, "month": 1125}

    @pytest.mark.parametrize(
        ("calls", "level"),
        [(7.9, "ok"), (8.0, "warning"), (9.9, "warning"), (10.0, "exceeded")],
    )
    async def test_levels_against_the_limit(
        self, db_session: AsyncSession, calls: float, level: str
    ) -> None:
        await spent(db_session, NOW - dt.timedelta(seconds=1), calls)

        status = await quota_status(db_session, NOW, SMALL)

        [minute] = [window for window in status.windows if window.name == "minute"]
        assert minute.level == level
        # The worst window decides the overall level
        assert status.level == level

    async def test_projects_month_end_use_from_the_last_seven_days(
        self, db_session: AsyncSession
    ) -> None:
        # 70 calls in the last 7 days: 10 a day
        await spent(db_session, NOW - dt.timedelta(days=2), 70)
        # Earlier this month, outside the 7 days
        await spent(db_session, dt.datetime(2026, 12, 2, tzinfo=dt.UTC), 30)

        status = await quota_status(db_session, NOW, SMALL)

        # 100 used, plus 10 a day for the 21.5 days left in December
        assert status.projected_month_end == pytest.approx(315.0)


class Upstream:
    """Counts requests and answers with one recorded forecast."""

    def __init__(self) -> None:
        self.calls = 0

    def handle(self, _request: httpx.Request) -> httpx.Response:
        self.calls += 1
        return httpx.Response(200, json=RECORDED_FORECAST)


class TestQuotaGuard:
    """Requests are refused before they cross a limit; cycles get the reserve"""

    async def fetch_one(self, open_session: SessionFactory, upstream: Upstream) -> None:
        log = ApiRequestLog(open_session, caller="test", limits=SMALL)
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(upstream.handle)
        ) as http:
            # One location, 9 variables, 7 days: one weighted call
            await OpenMeteoForecastClient(
                http, "https://weather.test", retry=NO_WAIT, log=log
            ).fetch([(31.5, 74.3)], days=7)

    async def test_outside_a_cycle_below_the_warning_level_is_allowed(
        self, db_session: AsyncSession, open_session: SessionFactory
    ) -> None:
        await spent(db_session, dt.datetime.now(dt.UTC), 5)
        upstream = Upstream()

        await self.fetch_one(open_session, upstream)

        assert upstream.calls == 1

    async def test_outside_a_cycle_the_warning_level_refuses(
        self, db_session: AsyncSession, open_session: SessionFactory
    ) -> None:
        # 7.5 + 1 would pass 8, the warning level of the 10-a-minute limit
        await spent(db_session, dt.datetime.now(dt.UTC), 7.5)
        upstream = Upstream()

        with pytest.raises(QuotaExceededError, match="minute"):
            await self.fetch_one(open_session, upstream)

        assert upstream.calls == 0

    async def test_a_cycle_may_use_the_reserve(
        self, db_session: AsyncSession, open_session: SessionFactory
    ) -> None:
        await spent(db_session, dt.datetime.now(dt.UTC), 7.5)
        upstream = Upstream()

        with bound_run_id(await a_run(db_session)):
            await self.fetch_one(open_session, upstream)

        assert upstream.calls == 1

    async def test_a_cycle_is_refused_at_the_limit(
        self, db_session: AsyncSession, open_session: SessionFactory
    ) -> None:
        await spent(db_session, dt.datetime.now(dt.UTC), 9.5)
        upstream = Upstream()

        with (
            bound_run_id(await a_run(db_session)),
            pytest.raises(QuotaExceededError),
        ):
            await self.fetch_one(open_session, upstream)

        assert upstream.calls == 0


async def a_run(session: AsyncSession) -> int:
    run = Run(trigger="test", status="running", started_at=dt.datetime.now(dt.UTC))
    session.add(run)
    await session.commit()
    return run.id


def HALF_AN_HOUR_AGO() -> dt.datetime:  # noqa: N802
    return dt.datetime.now(dt.UTC) - dt.timedelta(minutes=30)


class TestQuotaInCycles:
    """A cycle that starts past the warning level says so in its log"""

    @pytest.mark.usefixtures("upstream")
    async def test_a_cycle_above_the_warning_level_is_flagged(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        # Past 4,000, the warning level of the free tier's 5,000 an hour
        await spent(db_session, HALF_AN_HOUR_AGO(), 4100)

        run = (await client.post("/api/runs", headers=ADMIN)).json()

        events = await events_of(client, run["id"])
        [warning] = [event for event in events if event["type"] == "quota_warning"]
        assert warning["payload"]["windows"] == ["hour"]
        assert run["status"] == "succeeded"

    @pytest.mark.usefixtures("upstream")
    async def test_a_cycle_within_quota_is_not_flagged(
        self, client: AsyncClient
    ) -> None:
        run = (await client.post("/api/runs", headers=ADMIN)).json()

        events = await events_of(client, run["id"])
        assert "quota_warning" not in [event["type"] for event in events]


class TestUsageEndpoint:
    """GET /api/usage"""

    async def test_reports_each_window_and_the_projection(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        await spent(db_session, HALF_AN_HOUR_AGO(), 4100)

        usage = (await client.get("/api/usage")).json()

        windows = {window["name"]: window for window in usage["windows"]}
        assert windows["hour"] == {
            "name": "hour",
            "used": 4100,
            "limit": 5000,
            "level": "warning",
        }
        assert windows["minute"]["level"] == "ok"
        assert usage["level"] == "warning"
        assert usage["projected_month_end"] >= 4100
