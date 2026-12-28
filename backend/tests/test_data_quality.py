"""A cycle never reads bad source data as calm weather."""

import copy
from collections.abc import Callable
from typing import Any

from httpx import AsyncClient

from tests.conftest import (
    ADMIN_TOKEN,
    CALM_AIR_QUALITY,
    RECORDED_FORECAST,
    Upstream,
    approve_drafts,
)

LAHORE_LAT = "31.461437162052533"
ADMIN = {"X-Admin-Token": ADMIN_TOKEN}
QUALITY = "/api/districts/lahore/data-quality"


def rain(*millimetres: float | None) -> Callable[[str, str], dict[str, Any]]:
    def answer(lat: str, _lon: str) -> dict[str, Any]:
        payload: dict[str, Any] = copy.deepcopy(RECORDED_FORECAST)
        if lat == LAHORE_LAT:
            payload["daily"]["precipitation_sum"] = list(millimetres)
        return payload

    return answer


async def cycle(client: AsyncClient, upstream: Upstream, answer: Any) -> None:
    upstream.payload_for = answer
    response = await client.post("/api/runs", headers=ADMIN)
    assert response.json()["status"] == "succeeded", response.text


async def lahore_alerts(client: AsyncClient) -> list[tuple[str, str]]:
    response = await client.get(
        "/api/alerts", params={"district_id": "lahore", "status": "active"}
    )
    return [(alert["hazard"], alert["severity"]) for alert in response.json()]


async def insufficient(client: AsyncClient) -> dict[str, list[str]]:
    response = await client.get(QUALITY)
    assert response.status_code == 200, response.text
    return {row["hazard"]: row["checks"] for row in response.json()["insufficient"]}


class TestDataQuality:
    async def test_clean_data_reports_nothing(
        self, client: AsyncClient, upstream: Upstream
    ) -> None:
        await cycle(client, upstream, rain(0.0, 0.0, 0.0))

        assert await insufficient(client) == {}

    async def test_a_bad_value_marks_only_its_own_hazard(
        self, client: AsyncClient, upstream: Upstream
    ) -> None:
        await cycle(client, upstream, rain(0.0, None, -5.0))

        assert await insufficient(client) == {"heavy_rain": ["missing", "range"]}

    async def test_bad_data_does_not_cancel_an_alert(
        self, client: AsyncClient, upstream: Upstream
    ) -> None:
        await cycle(client, upstream, rain(0.0, 120.0, 60.0))
        await approve_drafts(client)

        await cycle(client, upstream, rain(0.0, None, None))

        assert await lahore_alerts(client) == [("heavy_rain", "severe")]

    async def test_bad_data_does_not_downgrade_an_alert(
        self, client: AsyncClient, upstream: Upstream
    ) -> None:
        await cycle(client, upstream, rain(0.0, 120.0, 60.0))
        await approve_drafts(client)

        await cycle(client, upstream, rain(0.0, 60.0, None))
        await approve_drafts(client)

        assert await lahore_alerts(client) == [("heavy_rain", "severe")]

    async def test_valid_days_still_raise_a_warning(
        self, client: AsyncClient, upstream: Upstream
    ) -> None:
        await cycle(client, upstream, rain(None, 120.0, 60.0))
        await approve_drafts(client)

        assert await lahore_alerts(client) == [("heavy_rain", "severe")]
        assert await insufficient(client) == {"heavy_rain": ["missing"]}

    async def test_an_impossible_value_raises_no_warning(
        self, client: AsyncClient, upstream: Upstream
    ) -> None:
        await cycle(client, upstream, rain(0.0, 9999.0, 0.0))
        await approve_drafts(client)

        assert await lahore_alerts(client) == []

    async def test_an_alert_still_expires_on_bad_data(
        self, client: AsyncClient, upstream: Upstream
    ) -> None:
        await cycle(client, upstream, rain(120.0, 0.0, 0.0))
        await approve_drafts(client)

        def later(lat: str, lon: str) -> dict[str, Any]:
            payload = rain(None, 0.0, 0.0)(lat, lon)
            payload["daily"]["time"] = ["2026-10-20", "2026-10-21", "2026-10-22"]
            return payload

        await cycle(client, upstream, later)

        assert await lahore_alerts(client) == []

    async def test_a_source_that_failed_leaves_its_hazard_insufficient(
        self, client: AsyncClient, upstream: Upstream
    ) -> None:
        assert upstream.air_quality is not None
        upstream.air_quality.failing = True

        await cycle(client, upstream, rain(0.0, 0.0, 0.0))

        assert await insufficient(client) == {"poor_air_quality": ["coverage"]}

    async def test_an_incomplete_air_forecast_is_short(
        self, client: AsyncClient, upstream: Upstream
    ) -> None:
        short = copy.deepcopy(CALM_AIR_QUALITY)
        short["hourly"] = {k: v[:48] for k, v in short["hourly"].items()}
        assert upstream.air_quality is not None
        upstream.air_quality.payload_for = lambda _lat, _lon: short

        await cycle(client, upstream, rain(0.0, 0.0, 0.0))

        assert await insufficient(client) == {"poor_air_quality": ["horizon"]}

    async def test_the_run_feed_records_the_failure(
        self, client: AsyncClient, upstream: Upstream
    ) -> None:
        await cycle(client, upstream, rain(0.0, None, 0.0))

        run = (await client.get("/api/runs")).json()[0]
        feed = await client.get(f"/api/runs/{run['id']}/events")

        assert "data_quality" in feed.text

    async def test_an_unknown_district_is_not_found(self, client: AsyncClient) -> None:
        response = await client.get("/api/districts/nowhere/data-quality")

        assert response.status_code == 404
