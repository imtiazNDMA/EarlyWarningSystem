"""Client for the Open-Meteo forecast API."""

import datetime as dt
import logging
from collections.abc import Sequence
from typing import Any

import httpx
from pydantic import BaseModel, ValidationError

from ews.sources.errors import SourceError
from ews.sources.transport import RetryPolicy, send
from ews.sources.usage import ApiRequestLog, RequestShape

logger = logging.getLogger(__name__)

SOURCE = "open-meteo-forecast"
# Hourly forecasts are fetched on demand for one district and stored apart
HOURLY_SOURCE = "open-meteo-hourly"

# API variable -> field on DailyForecast
DAILY_VARIABLES = {
    "temperature_2m_max": "temperature_max_c",
    "temperature_2m_min": "temperature_min_c",
    "precipitation_sum": "precipitation_mm",
    "precipitation_probability_max": "precipitation_probability_pct",
    "wind_speed_10m_max": "wind_speed_max_kmh",
    "wind_gusts_10m_max": "wind_gusts_max_kmh",
    "weather_code": "weather_code",
    "snowfall_sum": "snowfall_cm",
    "uv_index_max": "uv_index_max",
}

# API variable -> field on HourlyForecast; ten, so a location costs one call
HOURLY_VARIABLES = {
    "temperature_2m": "temperature_c",
    "precipitation": "precipitation_mm",
    "snowfall": "snowfall_cm",
    "precipitation_probability": "precipitation_probability_pct",
    "weather_code": "weather_code",
    "cloud_cover": "cloud_cover_pct",
    "wind_speed_10m": "wind_speed_kmh",
    "wind_direction_10m": "wind_direction_deg",
    "wind_gusts_10m": "wind_gusts_kmh",
    "is_day": "is_day",
}

Location = tuple[float, float]  # (lat, lon)


class DailyForecast(BaseModel):
    """One day of forecast for one location. Missing values are None."""

    date: dt.date
    temperature_max_c: float | None
    temperature_min_c: float | None
    precipitation_mm: float | None
    precipitation_probability_pct: float | None
    wind_speed_max_kmh: float | None
    wind_gusts_max_kmh: float | None
    weather_code: int | None
    snowfall_cm: float | None
    uv_index_max: float | None


class HourlyForecast(BaseModel):
    """One hour of forecast, in local time as sent. Missing values are None."""

    time: dt.datetime
    temperature_c: float | None
    precipitation_mm: float | None
    snowfall_cm: float | None
    precipitation_probability_pct: float | None
    weather_code: int | None
    cloud_cover_pct: float | None
    wind_speed_kmh: float | None
    wind_direction_deg: float | None
    wind_gusts_kmh: float | None
    is_day: bool | None


class LocationForecast(BaseModel):
    """Forecast for one location: the raw payload and its parsed days."""

    payload: dict[str, Any]
    days: list[DailyForecast]


def parse_daily(payload: dict[str, Any]) -> list[DailyForecast]:
    """Turn one location's payload into typed days.

    Raises:
        SourceError: If a variable is missing or the values are unusable
    """
    daily = payload.get("daily")
    if not isinstance(daily, dict) or "time" not in daily:
        raise SourceError(SOURCE, "response has no daily block")

    missing = [name for name in DAILY_VARIABLES if name not in daily]
    if missing:
        raise SourceError(SOURCE, f"response is missing {', '.join(missing)}")

    try:
        return [
            DailyForecast(
                date=day,
                **{
                    field: daily[variable][index]
                    for variable, field in DAILY_VARIABLES.items()
                },
            )
            for index, day in enumerate(daily["time"])
        ]
    except (IndexError, TypeError, ValidationError) as error:
        raise SourceError(SOURCE, f"unusable daily values: {error}") from error


def parse_hourly(payload: dict[str, Any]) -> list[HourlyForecast]:
    """Turn one location's payload into typed hours.

    Raises:
        SourceError: If a variable is missing or the values are unusable
    """
    hourly = payload.get("hourly")
    if not isinstance(hourly, dict) or "time" not in hourly:
        raise SourceError(HOURLY_SOURCE, "response has no hourly block")

    missing = [name for name in HOURLY_VARIABLES if name not in hourly]
    if missing:
        raise SourceError(HOURLY_SOURCE, f"response is missing {', '.join(missing)}")

    try:
        return [
            HourlyForecast(
                time=time,
                **{
                    field: hourly[variable][index]
                    for variable, field in HOURLY_VARIABLES.items()
                },
            )
            for index, time in enumerate(hourly["time"])
        ]
    except (IndexError, TypeError, ValidationError) as error:
        raise SourceError(HOURLY_SOURCE, f"unusable hourly values: {error}") from error


class OpenMeteoForecastClient:
    """Fetches daily forecasts, several locations per request."""

    def __init__(
        self,
        http: httpx.AsyncClient,
        base_url: str,
        timezone: str = "Asia/Karachi",
        retry: RetryPolicy | None = None,
        log: ApiRequestLog | None = None,
    ) -> None:
        self._http = http
        self._base_url = base_url
        self._timezone = timezone
        self._retry = retry or RetryPolicy()
        self._log = log

    async def fetch(
        self, locations: Sequence[Location], days: int
    ) -> list[LocationForecast]:
        """Fetch forecasts for the locations in a single request.

        Args:
            locations: (lat, lon) pairs
            days: Number of forecast days

        Returns:
            One forecast per location, in the order given

        Raises:
            SourceError: On a network failure, an error status or a bad payload
        """
        try:
            return await self._fetch(locations, days)
        except SourceError:
            logger.exception(
                "Forecast fetch failed for %s location(s), first at %s",
                len(locations),
                locations[0] if locations else None,
            )
            raise

    async def fetch_hourly(self, location: Location, days: int) -> dict[str, Any]:
        """Fetch one location's hourly forecast.

        Returns:
            The raw payload, once it has parsed

        Raises:
            SourceError: On a network failure, an error status or a bad payload
        """
        lat, lon = location
        params = {
            "latitude": str(lat),
            "longitude": str(lon),
            "hourly": ",".join(HOURLY_VARIABLES),
            "timezone": self._timezone,
            "forecast_days": str(days),
        }
        try:
            response = await send(
                self._http,
                HOURLY_SOURCE,
                self._base_url,
                params,
                self._retry,
                RequestShape(1, len(HOURLY_VARIABLES), days),
                self._log,
            )
            try:
                payload = response.json()
            except ValueError as error:
                raise SourceError(HOURLY_SOURCE, "response is not JSON") from error
            if not isinstance(payload, dict):
                raise SourceError(HOURLY_SOURCE, "response is not one location")
            parse_hourly(payload)
        except SourceError:
            logger.exception("Hourly forecast fetch failed at %s", location)
            raise
        return payload

    async def _fetch(
        self, locations: Sequence[Location], days: int
    ) -> list[LocationForecast]:
        params = {
            "latitude": ",".join(str(lat) for lat, _ in locations),
            "longitude": ",".join(str(lon) for _, lon in locations),
            "daily": ",".join(DAILY_VARIABLES),
            "timezone": self._timezone,
            "forecast_days": str(days),
        }
        response = await send(
            self._http,
            SOURCE,
            self._base_url,
            params,
            self._retry,
            RequestShape(len(locations), len(DAILY_VARIABLES), days),
            self._log,
        )

        try:
            body = response.json()
        except ValueError as error:
            raise SourceError(SOURCE, "response is not JSON") from error

        # One location comes back as an object, several as a list
        payloads = body if isinstance(body, list) else [body]
        if len(payloads) != len(locations):
            raise SourceError(
                SOURCE,
                f"asked for {len(locations)} locations but received {len(payloads)}",
            )
        return [
            LocationForecast(payload=payload, days=parse_daily(payload))
            for payload in payloads
        ]
