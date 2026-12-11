"""Tests for unattended monitoring: cycle failure handling and the scheduler."""

import asyncio
import datetime as dt
import signal

import httpx
import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ews.core.settings import Settings
from ews.cycles import worker
from ews.cycles.events import RunEventLog, SessionFactory
from ews.cycles.models import Run, RunEvent
from ews.cycles.schedule import fail_interrupted_runs, next_cycle_at
from ews.cycles.service import list_runs, run_cycle
from ews.cycles.worker import run_scheduled_cycle
from ews.sources.models import SourceSnapshot
from ews.sources.open_meteo import OpenMeteoForecastClient
from ews.sources.open_meteo_air_quality import OpenMeteoAirQualityClient
from tests.conftest import CALM_AIR_QUALITY, Upstream


async def cycle_against(
    handler: httpx.MockTransport,
    db_session: AsyncSession,
    open_session: SessionFactory,
    settings: Settings | None = None,
) -> None:
    async with httpx.AsyncClient(transport=handler) as http:
        await run_cycle(
            db_session,
            OpenMeteoForecastClient(http, base_url="https://weather.test"),
            OpenMeteoAirQualityClient(http, base_url="https://air.test"),
            settings or Settings(_env_file=None),
            trigger="scheduled",
            events=RunEventLog(open_session),
        )


class TestCycleFailures:
    async def test_an_unexpected_error_fails_the_run_and_is_raised(
        self, db_session: AsyncSession, open_session: SessionFactory
    ) -> None:
        def broken(_request: httpx.Request) -> httpx.Response:
            raise RuntimeError("a bug, not an outage")

        with pytest.raises(RuntimeError):
            await cycle_against(httpx.MockTransport(broken), db_session, open_session)

        [run] = await list_runs(db_session, limit=1)
        assert run.status == "failed"
        assert run.error is not None
        assert "a bug, not an outage" in run.error
        assert run.finished_at is not None

    async def test_a_cycle_past_its_timeout_fails(
        self, db_session: AsyncSession, open_session: SessionFactory
    ) -> None:
        async def stalled(_request: httpx.Request) -> httpx.Response:
            await asyncio.sleep(5)
            return httpx.Response(200, json={})

        # 60 ms
        settings = Settings(_env_file=None, cycle_timeout_minutes=0.001)

        await cycle_against(
            httpx.MockTransport(stalled), db_session, open_session, settings
        )

        [run] = await list_runs(db_session, limit=1)
        assert run.status == "failed"
        assert run.error is not None
        assert "timed out" in run.error


def utc(hour: int, minute: int = 0, day: int = 3) -> dt.datetime:
    return dt.datetime(2026, 12, day, hour, minute, tzinfo=dt.UTC)


class TestNextCycleAt:
    def test_is_the_next_boundary_counted_from_midnight_utc(self) -> None:
        assert next_cycle_at(utc(10, 24), interval_minutes=180) == utc(12)
        assert next_cycle_at(utc(0, 1), interval_minutes=180) == utc(3)
        assert next_cycle_at(utc(22, 30), interval_minutes=180) == utc(0, day=4)

    def test_a_time_on_a_boundary_waits_for_the_next_one(self) -> None:
        assert next_cycle_at(utc(12), interval_minutes=180) == utc(15)

    def test_is_none_when_scheduling_is_off(self) -> None:
        assert next_cycle_at(utc(12), interval_minutes=0) is None


class TestFailInterruptedRuns:
    async def test_fails_a_run_left_running_past_the_timeout(
        self, db_session: AsyncSession
    ) -> None:
        db_session.add(Run(trigger="scheduled", status="running", started_at=utc(8)))
        await db_session.commit()

        failed = await fail_interrupted_runs(db_session, utc(10), timeout_minutes=60)

        [run] = await list_runs(db_session, limit=1)
        assert failed == 1
        assert run.status == "failed"
        assert run.error is not None
        assert "interrupted" in run.error
        assert run.finished_at == utc(10)

    async def test_leaves_a_run_within_the_timeout_alone(
        self, db_session: AsyncSession
    ) -> None:
        db_session.add(Run(trigger="manual", status="running", started_at=utc(9, 30)))
        await db_session.commit()

        failed = await fail_interrupted_runs(db_session, utc(10), timeout_minutes=60)

        [run] = await list_runs(db_session, limit=1)
        assert failed == 0
        assert run.status == "running"


class TestRunScheduledCycle:
    async def scheduled(
        self,
        db_session: AsyncSession,
        open_session: SessionFactory,
        weather: Upstream,
        now: dt.datetime,
    ) -> Run | None:
        air = Upstream()
        air.payload_for = lambda _lat, _lon: CALM_AIR_QUALITY
        async with (
            httpx.AsyncClient(transport=httpx.MockTransport(weather.handle)) as w,
            httpx.AsyncClient(transport=httpx.MockTransport(air.handle)) as a,
        ):
            return await run_scheduled_cycle(
                db_session,
                OpenMeteoForecastClient(w, base_url="https://weather.test"),
                OpenMeteoAirQualityClient(a, base_url="https://air.test"),
                Settings(_env_file=None),
                RunEventLog(open_session),
                gateway=None,
                now=now,
            )

    async def test_runs_a_scheduled_cycle(
        self, db_session: AsyncSession, open_session: SessionFactory
    ) -> None:
        run = await self.scheduled(db_session, open_session, Upstream(), utc(12))

        assert run is not None
        assert run.trigger == "scheduled"
        assert run.status == "succeeded"

    async def test_skips_while_another_cycle_is_running(
        self, db_session: AsyncSession, open_session: SessionFactory
    ) -> None:
        db_session.add(
            Run(trigger="manual", status="running", started_at=dt.datetime.now(dt.UTC))
        )
        await db_session.commit()
        weather = Upstream()

        run = await self.scheduled(
            db_session, open_session, weather, dt.datetime.now(dt.UTC)
        )

        assert run is None
        assert weather.calls == 0

    async def test_clears_a_dead_run_before_starting(
        self, db_session: AsyncSession, open_session: SessionFactory
    ) -> None:
        stale = dt.datetime.now(dt.UTC) - dt.timedelta(hours=3)
        db_session.add(Run(trigger="scheduled", status="running", started_at=stale))
        await db_session.commit()

        run = await self.scheduled(
            db_session, open_session, Upstream(), dt.datetime.now(dt.UTC)
        )

        assert run is not None
        assert run.status == "succeeded"
        statuses = [r.status for r in await list_runs(db_session, limit=2)]
        assert statuses == ["succeeded", "failed"]


async def test_sigterm_during_a_cycle_rolls_back_and_fails_the_run(
    db_session: AsyncSession,
    open_session: SessionFactory,
    database_url: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    weather = Upstream()

    async def send(
        _http: httpx.AsyncClient, request: httpx.Request, **_kwargs: object
    ) -> httpx.Response:
        if request.url.host == "weather.test":
            return weather.handle(request)
        assert request.url.host == "air.test"
        # Forecast data has already been written in the run's open transaction.
        signal.raise_signal(signal.SIGTERM)
        await asyncio.Future[None]()
        pytest.fail("The stalled request should have been cancelled")

    monkeypatch.setattr(httpx.AsyncClient, "send", send)
    monkeypatch.setattr(worker, "create_session_factory", lambda _engine: open_session)
    monkeypatch.setattr(worker, "next_cycle_at", lambda now, _interval: now)
    settings = Settings(
        _env_file=None,
        database_url=database_url,
        open_meteo_forecast_url="https://weather.test",
        open_meteo_air_quality_url="https://air.test",
    )

    async with asyncio.timeout(5):
        await worker._run_worker(settings)

    [run] = await list_runs(db_session, limit=2)
    assert run.trigger == "scheduled"
    assert run.status == "failed"
    assert run.finished_at is not None
    assert run.error == "interrupted by worker shutdown"
    assert await db_session.scalar(select(SourceSnapshot.id)) is None
    last_event = await db_session.scalar(
        select(RunEvent).where(RunEvent.run_id == run.id).order_by(RunEvent.seq.desc())
    )
    assert last_event is not None
    assert last_event.type == "run_finished"
    assert last_event.payload["status"] == "failed"


class TestScheduleEndpoint:
    """Test cases for GET /api/schedule"""

    async def test_reports_the_interval_and_the_next_boundary(
        self, client: AsyncClient
    ) -> None:
        before = dt.datetime.now(dt.UTC)

        body = (await client.get("/api/schedule")).json()

        next_run = dt.datetime.fromisoformat(body["next_run_at"])
        assert body["interval_minutes"] == 180
        assert before < next_run <= before + dt.timedelta(hours=3)
        # Three-hour boundaries from midnight UTC: 00, 03, 06 ... 21
        assert (next_run.hour % 3, next_run.minute, next_run.second) == (0, 0, 0)
        assert body["last_run"] is None

    async def test_includes_the_latest_run(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        run = Run(trigger="scheduled", status="succeeded", started_at=utc(9))
        db_session.add(run)
        await db_session.commit()

        body = (await client.get("/api/schedule")).json()

        assert body["last_run"]["id"] == run.id
        assert body["last_run"]["status"] == "succeeded"

    async def test_has_no_next_run_when_scheduling_is_off(
        self, app: FastAPI, client: AsyncClient
    ) -> None:
        app.state.settings.cycle_interval_minutes = 0

        body = (await client.get("/api/schedule")).json()

        assert body["interval_minutes"] == 0
        assert body["next_run_at"] is None
