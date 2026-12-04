"""Tests for the district forecast endpoint and forecast ingestion."""

from datetime import UTC, datetime, timedelta

import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ews.forecasts.service import ingest_all_forecasts, store_snapshot
from ews.sources.models import SourceSnapshot
from ews.sources.open_meteo import HOURLY_SOURCE, SOURCE, OpenMeteoForecastClient
from tests.conftest import RECORDED_FORECAST, RECORDED_HOURLY, Upstream

LAHORE_PAYLOAD = RECORDED_FORECAST


class TestDistrictForecast:
    """Test cases for GET /api/districts/{id}/forecast"""

    @pytest.mark.usefixtures("upstream")
    async def test_fetches_and_returns_the_forecast(self, client: AsyncClient) -> None:
        response = await client.get("/api/districts/lahore/forecast")

        body = response.json()
        assert response.status_code == 200
        assert body["district_id"] == "lahore"
        assert body["source"] == "open-meteo-forecast"
        assert body["stale"] is False
        assert body["days"][0] == {
            "date": "2026-10-08",
            "temperature_max_c": 32.0,
            "temperature_min_c": 23.1,
            "precipitation_mm": 0.0,
            "precipitation_probability_pct": 37.0,
            "wind_speed_max_kmh": 9.9,
            "wind_gusts_max_kmh": 22.3,
            "weather_code": 0,
            "snowfall_cm": 0.0,
            "uv_index_max": 6.2,
        }
        assert len(body["days"]) == 3

    @pytest.mark.usefixtures("upstream")
    async def test_fetch_is_stored_as_a_snapshot(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        await client.get("/api/districts/lahore/forecast")

        snapshot = (await db_session.scalars(select(SourceSnapshot))).one()
        assert snapshot.district_id == "lahore"
        assert snapshot.source == SOURCE
        assert snapshot.payload == LAHORE_PAYLOAD
        assert datetime.now(UTC) - snapshot.fetched_at < timedelta(minutes=1)

    async def test_recent_snapshot_is_reused(
        self, client: AsyncClient, upstream: Upstream
    ) -> None:
        await client.get("/api/districts/lahore/forecast")
        await client.get("/api/districts/lahore/forecast")

        assert upstream.calls == 1

    async def test_old_snapshot_is_refreshed(
        self, client: AsyncClient, upstream: Upstream, db_session: AsyncSession
    ) -> None:
        yesterday = datetime.now(UTC) - timedelta(days=1)
        await store_snapshot(db_session, "lahore", SOURCE, LAHORE_PAYLOAD, yesterday)

        response = await client.get("/api/districts/lahore/forecast")

        assert upstream.calls == 1
        assert response.json()["stale"] is False

    async def test_old_snapshot_is_served_when_the_source_is_down(
        self, client: AsyncClient, upstream: Upstream, db_session: AsyncSession
    ) -> None:
        yesterday = datetime.now(UTC) - timedelta(days=1)
        await store_snapshot(db_session, "lahore", SOURCE, LAHORE_PAYLOAD, yesterday)
        upstream.failing = True

        response = await client.get("/api/districts/lahore/forecast")

        body = response.json()
        assert response.status_code == 200
        assert body["stale"] is True
        assert datetime.fromisoformat(body["fetched_at"]) == yesterday
        assert len(body["days"]) == 3

    async def test_source_down_with_no_snapshot_is_a_bad_gateway(
        self, client: AsyncClient, upstream: Upstream
    ) -> None:
        upstream.failing = True

        response = await client.get("/api/districts/lahore/forecast")

        assert response.status_code == 502
        assert response.json() == {
            "detail": "The forecast source is unavailable and no earlier forecast "
            "is stored for this district."
        }

    async def test_unknown_district_is_not_found(
        self, client: AsyncClient, upstream: Upstream
    ) -> None:
        response = await client.get("/api/districts/atlantis/forecast")

        assert response.status_code == 404
        assert upstream.calls == 0


class TestDistrictHourlyForecast:
    """Test cases for GET /api/districts/{id}/forecast/hourly"""

    URL = "/api/districts/lahore/forecast/hourly"

    @pytest.mark.usefixtures("upstream")
    async def test_fetches_and_returns_hours(self, client: AsyncClient) -> None:
        response = await client.get(self.URL)

        body = response.json()
        assert response.status_code == 200
        assert body["district_id"] == "lahore"
        assert body["source"] == "open-meteo-hourly"
        assert body["stale"] is False
        assert len(body["hours"]) == 48
        assert body["hours"][15] == {
            "time": "2026-10-08T15:00:00",
            "temperature_c": 30.0,
            "precipitation_mm": 0.4,
            "snowfall_cm": 0.0,
            "precipitation_probability_pct": 60.0,
            "weather_code": 61,
            "cloud_cover_pct": 80.0,
            "wind_speed_kmh": 8.0,
            "wind_direction_deg": 270.0,
            "wind_gusts_kmh": 18.0,
            "is_day": True,
        }

    async def test_asks_only_for_hourly_values(
        self, client: AsyncClient, upstream: Upstream
    ) -> None:
        await client.get(self.URL)

        params = upstream.requests[0].url.params
        assert "hourly" in params
        assert "daily" not in params

    @pytest.mark.usefixtures("upstream")
    async def test_stored_as_its_own_snapshot(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        await client.get(self.URL)

        snapshot = (await db_session.scalars(select(SourceSnapshot))).one()
        assert snapshot.source == HOURLY_SOURCE
        assert snapshot.payload == RECORDED_HOURLY

    async def test_recent_snapshot_is_reused(
        self, client: AsyncClient, upstream: Upstream
    ) -> None:
        await client.get(self.URL)
        await client.get(self.URL)

        assert upstream.calls == 1

    async def test_daily_snapshot_is_not_mistaken_for_hourly(
        self, client: AsyncClient, upstream: Upstream, db_session: AsyncSession
    ) -> None:
        now = datetime.now(UTC)
        await store_snapshot(db_session, "lahore", SOURCE, LAHORE_PAYLOAD, now)

        response = await client.get(self.URL)

        assert upstream.calls == 1
        assert len(response.json()["hours"]) == 48

    async def test_old_snapshot_is_served_when_the_source_is_down(
        self, client: AsyncClient, upstream: Upstream, db_session: AsyncSession
    ) -> None:
        yesterday = datetime.now(UTC) - timedelta(days=1)
        await store_snapshot(
            db_session, "lahore", HOURLY_SOURCE, RECORDED_HOURLY, yesterday
        )
        upstream.failing = True

        response = await client.get(self.URL)

        body = response.json()
        assert response.status_code == 200
        assert body["stale"] is True
        assert datetime.fromisoformat(body["fetched_at"]) == yesterday

    async def test_source_down_with_no_snapshot_is_a_bad_gateway(
        self, client: AsyncClient, upstream: Upstream
    ) -> None:
        upstream.failing = True

        response = await client.get(self.URL)

        assert response.status_code == 502
        assert response.json() == {
            "detail": "The forecast source is unavailable and no earlier hourly "
            "forecast is stored for this district."
        }

    async def test_unknown_district_is_not_found(
        self, client: AsyncClient, upstream: Upstream
    ) -> None:
        response = await client.get("/api/districts/atlantis/forecast/hourly")

        assert response.status_code == 404
        assert upstream.calls == 0


class TestIngestAllForecasts:
    """Test cases for ingest_all_forecasts"""

    async def test_stores_a_snapshot_for_every_district_in_batches(
        self, upstream: Upstream, db_session: AsyncSession
    ) -> None:
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(upstream.handle)
        ) as http:
            forecast_client = OpenMeteoForecastClient(http, base_url="https://w.test")

            stored = await ingest_all_forecasts(
                db_session, forecast_client, batch_size=50, days=3
            )

        count = await db_session.scalar(
            select(func.count()).select_from(SourceSnapshot)
        )
        assert len(stored) == 155
        assert count == 155
        assert upstream.calls == 4  # 155 districts in batches of 50
