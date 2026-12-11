"""Tests for the staff report on source request attempts and quota use."""

import datetime as dt

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from ews.sources.models import ApiRequest
from tests.test_auth import signed_in

PROVIDERS = "/api/monitoring/providers"


def attempt(
    minutes_ago: int = 5,
    *,
    number: int = 1,
    outcome: str = "ok",
    status: int | None = 200,
    locations: int = 1,
    calls: float = 1.0,
    size: int | None = 1000,
) -> ApiRequest:
    return ApiRequest(
        at=dt.datetime.now(dt.UTC) - dt.timedelta(minutes=minutes_ago),
        source="open-meteo-forecast",
        endpoint="https://weather.test/v1/forecast",
        caller="worker",
        attempt=number,
        location_count=locations,
        variable_count=9,
        days=7,
        weighted_calls_estimate=calls,
        outcome=outcome,
        status_code=status,
        latency_ms=120,
        response_bytes=size,
    )


class TestProviderReport:
    async def test_is_admin_only(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        assert (await client.get(PROVIDERS)).status_code == 401
        await signed_in(client, db_session, "viewer", "viewer")

        assert (await client.get(PROVIDERS)).status_code == 403

    async def test_no_attempts_is_no_samples_not_zero_bytes(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        await signed_in(client, db_session, "root", "admin")

        report = (await client.get(PROVIDERS)).json()

        assert report["status"] == "no_samples"
        assert report["attempts"] == 0
        assert report["response_bytes"] is None
        assert report["bytes_per_second"] is None

    async def test_counts_retries_after_a_timeout_and_a_429(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        db_session.add_all(
            [
                attempt(number=1, outcome="network_error", status=None, size=None),
                attempt(number=2, outcome="http_error", status=429, size=None),
                attempt(number=3),
            ]
        )
        await db_session.commit()
        await signed_in(client, db_session, "root", "admin")

        report = (await client.get(PROVIDERS)).json()

        assert report["attempts"] == 3
        assert report["operations"] == 1
        assert report["retries"] == 2
        assert report["failed_attempts"] == 2
        assert report["network_errors"] == 1
        assert report["rate_limited"] == 1
        # Only the answered attempt recorded a size
        assert report["attempts_with_bytes"] == 1
        assert report["response_bytes"] == 1000

    async def test_a_multi_location_request_counts_each_location(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        db_session.add(attempt(locations=50, calls=50.0))
        await db_session.commit()
        await signed_in(client, db_session, "root", "admin")

        report = (await client.get(PROVIDERS)).json()

        assert report["operations"] == 1
        assert report["estimated_weighted_calls"] == 50.0
        assert report["recent"][0]["location_count"] == 50
        # The hour window of the quota agrees with the estimate
        hour = next(w for w in report["quota"]["windows"] if w["name"] == "hour")
        assert hour["used"] == 50.0

    async def test_confirmed_use_is_unavailable_not_zero(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        db_session.add(attempt())
        await db_session.commit()
        await signed_in(client, db_session, "root", "admin")

        report = (await client.get(PROVIDERS)).json()

        assert report["estimated_weighted_calls"] == 1.0
        assert report["confirmed_weighted_calls"] is None

    async def test_ignores_attempts_older_than_the_window(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        db_session.add(attempt(minutes_ago=25 * 60))
        await db_session.commit()
        await signed_in(client, db_session, "root", "admin")

        assert (await client.get(PROVIDERS)).json()["status"] == "no_samples"
