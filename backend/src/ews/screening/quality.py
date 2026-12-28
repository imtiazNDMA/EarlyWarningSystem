"""Checks on ingested values, so bad data is never read as calm weather.

Pure logic with no I/O.
"""

from collections import Counter
from collections.abc import Collection, Sequence
from typing import NamedTuple

from pydantic import BaseModel

# Physically plausible bounds, wide on purpose: a value outside them is an error
# in the data, not extreme weather
BOUNDS: dict[str, tuple[float, float]] = {
    "temperature_max_c": (-60, 60),
    "temperature_min_c": (-60, 60),
    "precipitation_mm": (0, 1000),
    "precipitation_probability_pct": (0, 100),
    "wind_speed_max_kmh": (0, 300),
    "wind_gusts_max_kmh": (0, 400),
    "weather_code": (0, 99),
    "snowfall_cm": (0, 500),
    "uv_index_max": (0, 25),
    "pm2_5_mean_ug_m3": (0, 5000),
}


class Problem(NamedTuple):
    """One check a district's data failed."""

    check: str
    # The value it concerns; None when the whole record is affected
    metric: str | None


def check_days[Day: BaseModel](
    days: Sequence[Day], required: Collection[str], expected_days: int
) -> tuple[list[Day], list[Problem]]:
    """Check one district's daily values.

    Args:
        days: The parsed days
        required: Values that must be present on every day
        expected_days: How many days the forecast should cover

    Returns:
        The days with impossible values blanked, and the problems found
    """
    found: set[Problem] = set()
    if len(days) < expected_days:
        found.add(Problem("horizon", None))
    clean = []
    for day in days:
        values = day.model_dump()
        found.update(
            Problem("missing", name) for name in required if values[name] is None
        )
        impossible = {
            name: None
            for name, (low, high) in BOUNDS.items()
            if values.get(name) is not None and not low <= values[name] <= high
        }
        found.update(Problem("range", name) for name in impossible)
        clean.append(day.model_copy(update=impossible) if impossible else day)
    return clean, sorted(found, key=lambda p: (p.check, p.metric or ""))


def check_coverage(districts: Sequence[str], covered: Collection[str]) -> list[str]:
    """Districts in the registry with no snapshot."""
    return [district for district in districts if district not in set(covered)]


def check_duplicates(covered: Sequence[str]) -> list[str]:
    """Districts with more than one snapshot from the same source."""
    return [district for district, count in Counter(covered).items() if count > 1]
