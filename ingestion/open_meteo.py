import hashlib
import json
import logging
import time
from datetime import UTC, datetime
from uuid import uuid4

import requests

from domain.forecast import (
    DataQualityReport,
    DataStatus,
    ForecastRun,
    Location,
    freshness_windows,
)
from services.api_usage import record_call

logger = logging.getLogger(__name__)


class OpenMeteoProvider:
    """Fetch and validate a single location forecast from Open-Meteo."""

    DAILY_FIELDS = (
        "temperature_2m_max",
        "temperature_2m_min",
        "precipitation_sum",
        "precipitation_probability_max",
        "windspeed_10m_max",
        "windgusts_10m_max",
        "weathercode",
        "snowfall_sum",
        "uv_index_max",
    )

    HOURLY_FIELDS = (
        "temperature_2m",
        "apparent_temperature",
        "relative_humidity_2m",
        "dew_point_2m",
        "precipitation",
        "snowfall",
        "wind_speed_10m",
        "wind_gusts_10m",
        "wind_direction_10m",
        "surface_pressure",
        "cloud_cover",
        "visibility",
    )

    def __init__(
        self,
        base_url: str,
        timeout: int,
        fresh_seconds: int,
        stale_seconds: int,
        session: requests.Session | None = None,
    ) -> None:
        self.base_url = base_url
        self.timeout = timeout
        self.fresh_seconds = fresh_seconds
        self.stale_seconds = stale_seconds
        self.session = session or requests.Session()

    def fetch(self, location: Location, forecast_days: int) -> ForecastRun:
        params = {
            "latitude": location.latitude,
            "longitude": location.longitude,
            "daily": list(self.DAILY_FIELDS),
            "hourly": list(self.HOURLY_FIELDS),
            "timezone": location.timezone,
            "forecast_days": forecast_days,
        }
        start = time.monotonic()
        try:
            response = self.session.get(
                self.base_url, params=params, timeout=self.timeout
            )
            elapsed_ms = round((time.monotonic() - start) * 1000)
            response.raise_for_status()
            payload = response.json()
            record_call(
                provider="open-meteo",
                district=location.district,
                status_code=response.status_code,
                elapsed_ms=elapsed_ms,
                success=True,
            )
            logger.info(
                "open_meteo_fetch provider=%s district=%s status=%d "
                "elapsed_ms=%d forecast_days=%d",
                "open-meteo",
                location.district,
                response.status_code,
                elapsed_ms,
                forecast_days,
            )
        except requests.RequestException as exc:
            elapsed_ms = round((time.monotonic() - start) * 1000)
            status_code = getattr(exc.response, "status_code", None)
            record_call(
                provider="open-meteo",
                district=location.district,
                status_code=status_code,
                elapsed_ms=elapsed_ms,
                success=False,
                error_message=str(exc)[:200],
            )
            logger.error(
                "open_meteo_fetch provider=%s district=%s status=%s "
                "elapsed_ms=%d error=%s error_class=%s",
                "open-meteo",
                location.district,
                status_code or "timeout",
                elapsed_ms,
                str(exc)[:200],
                type(exc).__name__,
            )
            raise
        retrieved_at = datetime.now(UTC)
        quality = self._validate(payload, forecast_days)
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        checksum = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        fresh_until, usable_until = freshness_windows(
            retrieved_at, self.fresh_seconds, self.stale_seconds
        )
        return ForecastRun(
            run_id=str(uuid4()),
            provider="open-meteo",
            location=location,
            requested_days=forecast_days,
            retrieved_at=retrieved_at,
            fresh_until=fresh_until,
            usable_until=usable_until,
            payload=payload,
            quality=quality,
            checksum=checksum,
            source_url=response.url,
        )

    def _validate(self, payload: dict, forecast_days: int) -> DataQualityReport:
        daily = payload.get("daily")
        if not isinstance(daily, dict):
            return DataQualityReport(
                DataStatus.INVALID, forecast_days, 0, issues=("daily data missing",)
            )
        dates = daily.get("time")
        if not isinstance(dates, list):
            return DataQualityReport(
                DataStatus.INVALID, forecast_days, 0, issues=("daily time missing",)
            )
        issues = list(self._check_daily(daily, dates))
        hourly = payload.get("hourly")
        hourly_times, hourly_issues = self._parse_hourly(hourly)
        issues.extend(hourly_issues)
        returned_days = len(dates)
        if issues:
            status = DataStatus.INVALID
        elif returned_days < forecast_days:
            status = DataStatus.PARTIAL
            issues.append(
                f"provider returned {returned_days} of {forecast_days} requested days"
            )
        else:
            status = DataStatus.FRESH
        return DataQualityReport(
            status=status,
            expected_days=forecast_days,
            returned_days=returned_days,
            issues=tuple(issues),
        )

    @staticmethod
    def _check_daily(daily: dict, dates: list) -> list[str]:
        issues: list[str] = []
        for field in OpenMeteoProvider.DAILY_FIELDS:
            values = daily.get(field)
            if not isinstance(values, list) or len(values) != len(dates):
                issues.append(f"{field} length does not match daily time")
        return issues

    @staticmethod
    def _parse_hourly(hourly: object) -> tuple[list[str], list[str]]:
        if not isinstance(hourly, dict):
            return [], ["hourly data missing"]
        hourly_times = hourly.get("time", [])
        if not isinstance(hourly_times, list):
            return [], ["hourly time missing"]
        issues: list[str] = []
        for field in OpenMeteoProvider.HOURLY_FIELDS:
            values = hourly.get(field)
            if not isinstance(values, list) or len(values) != len(hourly_times):
                issues.append(f"{field} length does not match hourly time")
        return hourly_times, issues
