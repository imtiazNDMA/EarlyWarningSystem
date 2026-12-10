import datetime as dt

from ews.forecasts.meteogram import daily_snapshots
from ews.sources.open_meteo import HourlyForecast


def test_local_daily_precipitation_splits_cross_midnight_steps() -> None:
    start = dt.datetime(2026, 12, 7, 23)
    hours = [
        HourlyForecast(
            time=start + dt.timedelta(hours=6 * step),
            temperature_c=float(step),
            precipitation_mm=6.0 if step else None,
            snowfall_cm=None,
            precipitation_probability_pct=None,
            weather_code=None,
            cloud_cover_pct=25.0,
            wind_speed_kmh=12.0,
            wind_direction_deg=None,
            wind_gusts_kmh=None,
            is_day=None,
        )
        for step in range(6)
    ]

    before, complete, after = daily_snapshots(hours, cadence=6)
    assert before.precipitation_mm is None
    assert complete.date == dt.date(2026, 12, 8)
    assert complete.precipitation_mm == 24.0
    assert complete.temperature_max_c == 4.0
    assert after.precipitation_mm is None
