"""Tests for the Open-Meteo forecast client, against a recorded response."""

import json
from collections.abc import Callable
from datetime import date, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest

from ews.sources.errors import SourceError
from ews.sources.open_meteo import (
    HOURLY_VARIABLES,
    OpenMeteoForecastClient,
    parse_hourly,
)
from ews.sources.transport import RetryPolicy

FIXTURES = Path(__file__).parent / "fixtures"
RECORDED: list[dict[str, Any]] = json.loads(
    (FIXTURES / "open_meteo_forecast_two_locations.json").read_text(encoding="utf-8")
)

LAHORE = (31.4614, 74.3552)
KARACHI = (24.9469, 67.0585)

Handler = Callable[[httpx.Request], httpx.Response]


class Waits:
    """Stands in for asyncio.sleep: records each wait instead of waiting."""

    def __init__(self) -> None:
        self.seconds: list[float] = []

    async def __call__(self, seconds: float) -> None:
        self.seconds.append(seconds)


def client_answering(
    handler: Handler,
    requests: list[httpx.Request] | None = None,
    waits: Waits | None = None,
) -> OpenMeteoForecastClient:
    """A client whose HTTP calls are answered by the handler."""

    def record(request: httpx.Request) -> httpx.Response:
        if requests is not None:
            requests.append(request)
        return handler(request)

    http = httpx.AsyncClient(transport=httpx.MockTransport(record))
    return OpenMeteoForecastClient(
        http,
        base_url="https://weather.test/v1/forecast",
        retry=RetryPolicy(sleep=waits or Waits()),
    )


def in_turn(*responses: httpx.Response) -> Handler:
    """A handler that sends the responses in order, one per request."""
    queue = list(responses)
    return lambda _request: queue.pop(0)


def answer(status: int, body: Any) -> Handler:
    """A handler that always sends the same JSON response."""
    return lambda _request: httpx.Response(status, json=body)


class TestFetch:
    """Test cases for OpenMeteoForecastClient.fetch"""

    async def test_requests_all_locations_in_one_call(self) -> None:
        requests: list[httpx.Request] = []
        client = client_answering(answer(200, RECORDED), requests)

        await client.fetch([LAHORE, KARACHI], days=3)

        assert len(requests) == 1
        params = requests[0].url.params
        assert params["latitude"] == "31.4614,24.9469"
        assert params["longitude"] == "74.3552,67.0585"
        assert params["forecast_days"] == "3"
        assert params["timezone"] == "Asia/Karachi"

    async def test_returns_typed_days_for_each_location_in_order(self) -> None:
        client = client_answering(answer(200, RECORDED))

        lahore, karachi = await client.fetch([LAHORE, KARACHI], days=3)

        assert [day.date for day in lahore.days] == [
            date(2026, 10, 8),
            date(2026, 10, 9),
            date(2026, 10, 10),
        ]
        last = lahore.days[2]
        assert last.temperature_max_c == 28.0
        assert last.temperature_min_c == 22.3
        assert last.precipitation_mm == 0.3
        assert last.precipitation_probability_pct == 14
        assert last.wind_speed_max_kmh == 22.7
        assert last.wind_gusts_max_kmh == 51.1
        assert last.weather_code == 51
        assert last.snowfall_cm == 0.0
        assert last.uv_index_max == 6.1
        assert karachi.payload == RECORDED[1]

    async def test_single_location_response_is_an_object_not_a_list(self) -> None:
        client = client_answering(answer(200, RECORDED[0]))

        (lahore,) = await client.fetch([LAHORE], days=3)

        assert lahore.payload == RECORDED[0]
        assert len(lahore.days) == 3

    async def test_missing_values_become_none(self) -> None:
        payload = json.loads(json.dumps(RECORDED[0]))
        payload["daily"]["uv_index_max"] = [None, None, None]
        client = client_answering(answer(200, payload))

        (lahore,) = await client.fetch([LAHORE], days=3)

        assert lahore.days[0].uv_index_max is None

    async def test_error_status_raises_with_the_reason(self) -> None:
        body = {"error": True, "reason": "Minutely API request limit exceeded"}
        client = client_answering(answer(429, body))

        with pytest.raises(SourceError, match=r"429.*request limit exceeded"):
            await client.fetch([LAHORE], days=3)

    async def test_network_failure_raises(self) -> None:
        def refuse(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("connection refused", request=request)

        client = client_answering(refuse)

        with pytest.raises(SourceError, match="connection refused"):
            await client.fetch([LAHORE], days=3)

    async def test_wrong_number_of_locations_raises(self) -> None:
        client = client_answering(answer(200, RECORDED))

        with pytest.raises(SourceError, match=r"3 locations.*2"):
            await client.fetch([LAHORE, KARACHI, LAHORE], days=3)

    async def test_malformed_payload_raises(self) -> None:
        client = client_answering(answer(200, {"daily": {"time": ["2026-10-08"]}}))

        with pytest.raises(SourceError, match="temperature_2m_max"):
            await client.fetch([LAHORE], days=3)


class TestRetries:
    """Transient failures are retried with backoff before the source fails."""

    async def test_retries_a_server_error_then_succeeds(self) -> None:
        requests: list[httpx.Request] = []
        waits = Waits()
        client = client_answering(
            in_turn(httpx.Response(503), httpx.Response(200, json=RECORDED)),
            requests,
            waits,
        )

        forecasts = await client.fetch([LAHORE, KARACHI], days=3)

        assert len(forecasts) == 2
        assert len(requests) == 2
        # One wait, between the attempts, no longer than the 1 s base delay
        assert len(waits.seconds) == 1
        assert 0 <= waits.seconds[0] <= 1.0

    async def test_gives_up_after_the_last_attempt(self) -> None:
        requests: list[httpx.Request] = []
        waits = Waits()
        client = client_answering(answer(503, {"reason": "busy"}), requests, waits)

        with pytest.raises(SourceError, match="HTTP 503: busy"):
            await client.fetch([LAHORE], days=3)

        assert len(requests) == 3
        # Backoff doubles: up to 1 s, then up to 2 s
        assert len(waits.seconds) == 2
        assert 0 <= waits.seconds[0] <= 1.0
        assert 0 <= waits.seconds[1] <= 2.0

    async def test_a_rate_limit_waits_as_long_as_the_server_asks(self) -> None:
        waits = Waits()
        client = client_answering(
            in_turn(
                httpx.Response(429, headers={"Retry-After": "7"}),
                httpx.Response(200, json=RECORDED),
            ),
            waits=waits,
        )

        await client.fetch([LAHORE, KARACHI], days=3)

        assert waits.seconds == [7.0]

    async def test_a_client_error_is_not_retried(self) -> None:
        requests: list[httpx.Request] = []
        waits = Waits()
        client = client_answering(
            answer(400, {"reason": "bad latitude"}), requests, waits
        )

        with pytest.raises(SourceError, match="HTTP 400: bad latitude"):
            await client.fetch([LAHORE], days=3)

        assert len(requests) == 1
        assert waits.seconds == []

    async def test_a_timeout_is_retried(self) -> None:
        calls = 0

        def slow_then_fine(request: httpx.Request) -> httpx.Response:
            nonlocal calls
            calls += 1
            if calls == 1:
                raise httpx.ReadTimeout("timed out", request=request)
            return httpx.Response(200, json=RECORDED)

        forecasts = await client_answering(slow_then_fine).fetch(
            [LAHORE, KARACHI], days=3
        )

        assert len(forecasts) == 2
        assert calls == 2

    async def test_a_rate_limit_longer_than_the_cap_fails_at_once(self) -> None:
        requests: list[httpx.Request] = []
        waits = Waits()
        # An exhausted daily quota: waiting within the run cannot help
        client = client_answering(
            lambda _request: httpx.Response(429, headers={"Retry-After": "3600"}),
            requests,
            waits,
        )

        with pytest.raises(SourceError, match="HTTP 429"):
            await client.fetch([LAHORE], days=3)

        assert len(requests) == 1
        assert waits.seconds == []


def hourly_payload(**overrides: list[Any]) -> dict[str, Any]:
    """One location's hourly payload: two hours, each variable a two-item list."""
    hourly: dict[str, list[Any]] = {
        "time": ["2026-12-04T00:00", "2026-12-04T01:00"],
        "temperature_2m": [-2.1, -2.4],
        "precipitation": [0.0, 0.2],
        "snowfall": [0.0, 0.0],
        "precipitation_probability": [5, 10],
        "weather_code": [0, 53],
        "cloud_cover": [0, 70],
        "wind_speed_10m": [6.1, 7.0],
        "wind_direction_10m": [200, 210],
        "wind_gusts_10m": [12.0, 14.4],
        "is_day": [0, 1],
    }
    hourly.update(overrides)
    return {"latitude": 35.3, "longitude": 75.6, "hourly": hourly}


class TestFetchHourly:
    """Test cases for OpenMeteoForecastClient.fetch_hourly and parse_hourly"""

    async def test_asks_for_the_ten_hourly_variables(self) -> None:
        requests: list[httpx.Request] = []
        client = client_answering(answer(200, hourly_payload()), requests)

        await client.fetch_hourly(LAHORE, days=7)

        params = requests[0].url.params
        assert params["hourly"] == (
            "temperature_2m,precipitation,snowfall,precipitation_probability,"
            "weather_code,cloud_cover,wind_speed_10m,wind_direction_10m,"
            "wind_gusts_10m,is_day"
        )
        assert len(HOURLY_VARIABLES) == 10
        assert params["timezone"] == "Asia/Karachi"
        assert params["forecast_days"] == "7"
        assert "daily" not in params

    async def test_returns_the_payload(self) -> None:
        client = client_answering(answer(200, hourly_payload()))

        payload = await client.fetch_hourly(LAHORE, days=7)

        assert payload == hourly_payload()

    def test_parses_hours(self) -> None:
        hours = parse_hourly(hourly_payload())

        assert len(hours) == 2
        assert hours[1].time == datetime(2026, 12, 4, 1)
        assert hours[1].precipitation_mm == 0.2
        assert hours[1].cloud_cover_pct == 70
        assert hours[1].wind_direction_deg == 210
        assert hours[0].is_day is False
        assert hours[1].is_day is True

    def test_missing_variable_is_a_source_error(self) -> None:
        payload = hourly_payload()
        del payload["hourly"]["cloud_cover"]

        with pytest.raises(SourceError, match="cloud_cover"):
            parse_hourly(payload)

    def test_null_values_stay_none(self) -> None:
        hours = parse_hourly(hourly_payload(temperature_2m=[None, 1.5]))

        assert hours[0].temperature_c is None
        assert hours[1].temperature_c == 1.5

    async def test_bad_payload_is_a_source_error(self) -> None:
        client = client_answering(answer(200, {"hourly": {"time": []}}))

        with pytest.raises(SourceError):
            await client.fetch_hourly(LAHORE, days=7)
