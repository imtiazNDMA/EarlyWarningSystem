"""Daily summaries from native ECMWF model steps in Pakistan time."""

import datetime as dt
from collections import defaultdict
from typing import Literal

from pydantic import AwareDatetime, BaseModel

from ews.sources.open_meteo import DailyForecast, HourlyForecast

PKT = dt.timezone(dt.timedelta(hours=5), "PKT")
Model = Literal["ifs", "aifs-single"]


class Meteogram(BaseModel):
    district_id: str
    source: Model
    initialization: AwareDatetime
    fetched_at: AwareDatetime
    gridpoint: tuple[float, float]
    cadence_hours: Literal[3, 6]
    days: list[DailyForecast]
    hours: list[HourlyForecast]


def daily_snapshots(hours: list[HourlyForecast], cadence: int) -> list[DailyForecast]:
    points: dict[dt.date, list[HourlyForecast]] = defaultdict(list)
    totals: dict[dt.date, float] = defaultdict(float)
    coverage: dict[dt.date, float] = defaultdict(float)
    for hour in hours:
        points[hour.time.date()].append(hour)
        if hour.precipitation_mm is None:
            continue
        start = hour.time - dt.timedelta(hours=cadence)
        midnight = dt.datetime.combine(hour.time.date(), dt.time.min, hour.time.tzinfo)
        pieces = [(start.date(), (min(midnight, hour.time) - start).total_seconds())]
        if start >= midnight:
            pieces = [(hour.time.date(), cadence * 3600)]
        else:
            pieces.append((hour.time.date(), (hour.time - midnight).total_seconds()))
        for day, seconds in pieces:
            coverage[day] += seconds
            totals[day] += hour.precipitation_mm * seconds / (cadence * 3600)
    return [
        DailyForecast(
            date=day,
            temperature_max_c=max(temperatures, default=None),
            temperature_min_c=min(temperatures, default=None),
            precipitation_mm=totals[day] if coverage[day] == 86400 else None,
            precipitation_probability_pct=None,
            wind_speed_max_kmh=max(
                (h.wind_speed_kmh for h in samples if h.wind_speed_kmh is not None),
                default=None,
            ),
            wind_gusts_max_kmh=None,
            weather_code=None,
            snowfall_cm=None,
            uv_index_max=None,
        )
        for day, samples in sorted(points.items())
        for temperatures in [
            [h.temperature_c for h in samples if h.temperature_c is not None]
        ]
    ]
