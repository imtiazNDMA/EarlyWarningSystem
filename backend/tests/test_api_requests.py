"""Tests for the record of requests made to external data sources."""

import asyncio

import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from ews.core.db import create_session_factory
from ews.core.settings import Settings
from ews.cycles.events import RunEventLog
from ews.cycles.models import Run, RunEvent
from ews.cycles.service import run_cycle
from ews.sources.models import ApiRequest
from ews.sources.open_meteo import OpenMeteoForecastClient
from ews.sources.open_meteo_air_quality import OpenMeteoAirQualityClient
from ews.sources.transport import RetryPolicy
from ews.sources.usage import ApiRequestLog, list_api_requests, weighted_calls
from tests.conftest import ADMIN_TOKEN, Upstream

ADMIN = {"X-Admin-Token": ADMIN_TOKEN}


class TestWeightedCalls:
    """Open-Meteo's call weighting, as an estimate"""

    @pytest.mark.parametrize(
        ("variables", "days", "expected"),
        [
            # The two examples on open-meteo.com/en/pricing
            (15, 14, 1.5),
            (15, 28, 3.0),
            # Within 10 variables and two weeks, one call
            (10, 14, 1.0),
            (1, 1, 1.0),
        ],
    )
    def test_matches_open_meteos_examples_for_one_location(
        self, variables: int, days: int, expected: float
    ) -> None:
        assert weighted_calls(locations=1, variables=variables, days=days) == expected

    def test_counts_each_location(self) -> None:
        # Our forecast batch: 50 districts, 9 daily variables, 7 days
        assert weighted_calls(locations=50, variables=9, days=7) == 50.0


class TestRequestLog:
    """Every attempt at a source request leaves a row"""

    @pytest.mark.usefixtures("upstream")
    async def test_a_cycle_records_one_row_per_request(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        run = (await client.post("/api/runs", headers=ADMIN)).json()

        rows = await list_api_requests(db_session, run_id=run["id"])

        forecast = [row for row in rows if row.source == "open-meteo-forecast"]
        air = [row for row in rows if row.source == "open-meteo-air-quality"]
        # 155 districts in batches of 50
        assert [row.location_count for row in forecast] == [50, 50, 50, 5]
        assert [row.location_count for row in air] == [50, 50, 50, 5]
        assert sum(row.weighted_calls_estimate for row in forecast) == 155.0
        first = forecast[0]
        assert (first.attempt, first.status_code, first.outcome) == (1, 200, "ok")
        assert first.caller == "api"
        assert first.variable_count == 9
        assert first.days == 7
        assert first.response_bytes is not None
        assert first.response_bytes > 0
        # The endpoint, never the query string
        assert first.endpoint == "https://weather.test"

    async def test_a_retried_request_has_a_row_per_attempt(
        self, client: AsyncClient, upstream: Upstream, db_session: AsyncSession
    ) -> None:
        upstream.fail_on_call = 1

        run = (await client.post("/api/runs", headers=ADMIN)).json()

        rows = await list_api_requests(db_session, run_id=run["id"])
        forecast = [row for row in rows if row.source == "open-meteo-forecast"]
        outcomes = [(row.attempt, row.status_code, row.outcome) for row in forecast]
        assert outcomes[:2] == [(1, 503, "http_error"), (2, 200, "ok")]
        assert len(forecast) == 5


class TestRequestLogOutlivesARollback:
    """Test cases on real commits: a failed run's requests stay recorded"""

    async def test_a_failed_run_keeps_its_request_rows(
        self, engine: AsyncEngine
    ) -> None:
        upstream = Upstream()
        upstream.failing = True
        open_session = create_session_factory(engine)
        run_id = None
        try:
            async with (
                httpx.AsyncClient(
                    transport=httpx.MockTransport(upstream.handle)
                ) as http,
                open_session() as session,
            ):
                log = ApiRequestLog(open_session, caller="test")
                no_wait = RetryPolicy(sleep=lambda _s: asyncio.sleep(0))
                run = await run_cycle(
                    session,
                    OpenMeteoForecastClient(
                        http, "https://weather.test", retry=no_wait, log=log
                    ),
                    OpenMeteoAirQualityClient(
                        http, "https://air.test", retry=no_wait, log=log
                    ),
                    Settings(_env_file=None),
                    trigger="manual",
                    events=RunEventLog(open_session),
                )
                run_id = run.id

            async with open_session() as session:
                rows = await list_api_requests(session, run_id=run_id)

            assert run.status == "failed"
            assert [(row.attempt, row.outcome) for row in rows] == [
                (1, "http_error"),
                (2, "http_error"),
                (3, "http_error"),
            ]
        finally:
            # These rows were really committed, so the usual rollback misses them
            async with open_session() as session:
                await session.execute(
                    delete(ApiRequest).where(ApiRequest.run_id == run_id)
                )
                await session.execute(delete(RunEvent).where(RunEvent.run_id == run_id))
                await session.execute(delete(Run).where(Run.id == run_id))
                await session.commit()
