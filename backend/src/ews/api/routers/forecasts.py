"""District forecast endpoint."""

import datetime as dt
import logging

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, ValidationError

from ews.api.dependencies import ForecastClientDep, SessionDep, SettingsDep
from ews.districts.models import District
from ews.forecasts.meteogram import Meteogram, Model
from ews.forecasts.service import current_forecast_snapshot, current_hourly_snapshot
from ews.sources.errors import SourceError
from ews.sources.open_meteo import (
    DailyForecast,
    HourlyForecast,
    parse_daily,
    parse_hourly,
)

router = APIRouter(prefix="/districts", tags=["forecasts"])
log = logging.getLogger(__name__)


@router.get("/{district_id}/forecast/meteogram/{model}")
def district_meteogram(
    district_id: str, model: Model, settings: SettingsDep
) -> Meteogram | None:
    """Return the stored ECMWF point forecast at its native time steps."""
    root = settings.ecmwf_meteogram_directory
    if (
        root is None
        or not district_id.isascii()
        or not district_id.replace("-", "").isalnum()
    ):
        return None
    path = root / model / f"{district_id}.json"
    try:
        report = Meteogram.model_validate_json(path.read_bytes())
    except FileNotFoundError:
        return None
    except (OSError, ValidationError):
        log.warning("Could not load %s meteogram for %s", model, district_id)
        return None
    return (
        report if report.district_id == district_id and report.source == model else None
    )


class ForecastOut(BaseModel):
    """Daily forecast for a district, with where and when it came from."""

    district_id: str
    source: str
    fetched_at: dt.datetime
    # True when the source could not be reached and an older forecast is shown
    stale: bool
    days: list[DailyForecast]


class HourlyForecastOut(BaseModel):
    """Hourly forecast for a district, with where and when it came from."""

    district_id: str
    source: str
    fetched_at: dt.datetime
    # True when the source could not be reached and an older forecast is shown
    stale: bool
    # Local Pakistan time, as the source sends it
    hours: list[HourlyForecast]


async def _district(session: SessionDep, district_id: str) -> District:
    district = await session.get(District, district_id)
    if district is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Unknown district: {district_id}",
        )
    return district


@router.get(
    "/{district_id}/forecast",
    responses={
        status.HTTP_404_NOT_FOUND: {"description": "Unknown district"},
        status.HTTP_502_BAD_GATEWAY: {
            "description": "Forecast source unavailable and nothing stored"
        },
    },
)
async def district_forecast(
    district_id: str,
    session: SessionDep,
    settings: SettingsDep,
    client: ForecastClientDep,
) -> ForecastOut:
    """Latest daily forecast for a district, refreshed when it is too old."""
    district = await _district(session, district_id)

    try:
        snapshot, stale = await current_forecast_snapshot(
            session,
            client,
            district,
            max_age=dt.timedelta(seconds=settings.forecast_max_age_seconds),
            days=settings.forecast_days,
        )
    except SourceError as error:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=(
                "The forecast source is unavailable and no earlier forecast is "
                "stored for this district."
            ),
        ) from error
    await session.commit()

    return ForecastOut(
        district_id=district.id,
        source=snapshot.source,
        fetched_at=snapshot.fetched_at,
        stale=stale,
        days=parse_daily(snapshot.payload),
    )


@router.get(
    "/{district_id}/forecast/hourly",
    responses={
        status.HTTP_404_NOT_FOUND: {"description": "Unknown district"},
        status.HTTP_502_BAD_GATEWAY: {
            "description": "Forecast source unavailable and nothing stored"
        },
    },
)
async def district_hourly_forecast(
    district_id: str,
    session: SessionDep,
    settings: SettingsDep,
    client: ForecastClientDep,
) -> HourlyForecastOut:
    """Latest hourly forecast for a district, fetched when someone asks for it."""
    district = await _district(session, district_id)

    try:
        snapshot, stale = await current_hourly_snapshot(
            session,
            client,
            district,
            max_age=dt.timedelta(seconds=settings.forecast_max_age_seconds),
            days=settings.forecast_days,
        )
    except SourceError as error:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=(
                "The forecast source is unavailable and no earlier hourly forecast "
                "is stored for this district."
            ),
        ) from error
    await session.commit()

    return HourlyForecastOut(
        district_id=district.id,
        source=snapshot.source,
        fetched_at=snapshot.fetched_at,
        stale=stale,
        hours=parse_hourly(snapshot.payload),
    )
