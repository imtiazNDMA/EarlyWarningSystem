"""Data-quality checks on ingested values."""

import datetime as dt

from ews.screening.quality import Problem, check_coverage, check_days, check_duplicates
from ews.sources.open_meteo import DailyForecast

REQUIRED = ("precipitation_mm", "wind_gusts_max_kmh")


def day(number: int, **values: float | None) -> DailyForecast:
    fields = dict.fromkeys(DailyForecast.model_fields) | {
        "date": dt.date(2026, 10, number),
        "precipitation_mm": 1.0,
        "wind_gusts_max_kmh": 20.0,
    }
    return DailyForecast.model_validate(fields | values)


def test_clean_days_raise_nothing() -> None:
    days = [day(8), day(9)]

    assert check_days(days, REQUIRED, expected_days=2) == (days, [])


def test_a_missing_required_value_is_a_problem() -> None:
    _, problems = check_days(
        [day(8), day(9, precipitation_mm=None)], REQUIRED, expected_days=2
    )

    assert problems == [Problem("missing", "precipitation_mm")]


def test_an_impossible_value_is_a_problem_and_is_dropped() -> None:
    days, problems = check_days(
        [day(8, precipitation_mm=-1.0), day(9, wind_gusts_max_kmh=900.0)],
        REQUIRED,
        expected_days=2,
    )

    assert problems == [
        Problem("range", "precipitation_mm"),
        Problem("range", "wind_gusts_max_kmh"),
    ]
    assert days[0].precipitation_mm is None
    assert days[1].wind_gusts_max_kmh is None


def test_a_short_forecast_is_a_problem_for_every_metric() -> None:
    _, problems = check_days([day(8)], REQUIRED, expected_days=2)

    assert problems == [Problem("horizon", None)]


def test_a_district_without_a_snapshot_is_not_covered() -> None:
    assert check_coverage(["lahore", "quetta"], ["lahore"]) == ["quetta"]


def test_a_district_with_two_snapshots_is_duplicated() -> None:
    assert check_duplicates(["lahore", "quetta", "lahore"]) == ["lahore"]
