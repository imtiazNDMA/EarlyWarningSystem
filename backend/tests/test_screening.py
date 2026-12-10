"""Tests for hazard screening rules and the packaged thresholds."""

import hashlib
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from ews.screening.rules import HazardRule, screen
from ews.screening.thresholds import load_rules, parse_rules, thresholds_version
from ews.sources.open_meteo import DailyForecast

RAIN = HazardRule(
    hazard="heavy_rain",
    metric="precipitation_mm",
    unit="mm",
    levels={"moderate": 50, "severe": 100, "extreme": 150},
)
HEAT = HazardRule(
    hazard="heatwave",
    metric="temperature_max_c",
    unit="°C",
    levels={"moderate": 42, "severe": 45, "extreme": 48},
    province_levels={"gilgit baltistan": {"moderate": 35, "severe": 38, "extreme": 41}},
)


def day(day_of_month: int, **values: float | None) -> DailyForecast:
    """A calm October day, with the given values replaced."""
    calm: dict[str, Any] = {
        "temperature_max_c": 30.0,
        "temperature_min_c": 20.0,
        "precipitation_mm": 0.0,
        "precipitation_probability_pct": 0.0,
        "wind_speed_max_kmh": 10.0,
        "wind_gusts_max_kmh": 20.0,
        "weather_code": 0,
        "snowfall_cm": 0.0,
        "uv_index_max": 5.0,
    }
    return DailyForecast(date=date(2026, 10, day_of_month), **{**calm, **values})


class TestScreen:
    """Test cases for screen"""

    def test_calm_forecast_raises_no_signal(self) -> None:
        assert screen([day(8), day(9)], "Punjab", [RAIN, HEAT]) == []

    @pytest.mark.parametrize(
        ("rainfall", "level"),
        [
            (49.9, None),
            (50.0, "moderate"),
            (99.9, "moderate"),
            (100.0, "severe"),
            (149.9, "severe"),
            (150.0, "extreme"),
            (400.0, "extreme"),
        ],
    )
    def test_level_is_reached_at_the_threshold_itself(
        self, rainfall: float, level: str | None
    ) -> None:
        signals = screen([day(8, precipitation_mm=rainfall)], "Punjab", [RAIN])

        assert [signal.level for signal in signals] == ([level] if level else [])

    def test_signal_reports_what_triggered_it(self) -> None:
        days = [
            day(8),
            day(9, precipitation_mm=60.0),
            day(10, precipitation_mm=120.0),
            day(11, precipitation_mm=20.0),
        ]

        (signal,) = screen(days, "Punjab", [RAIN])

        assert signal.hazard == "heavy_rain"
        assert signal.level == "severe"
        assert signal.metric == "precipitation_mm"
        assert signal.unit == "mm"
        assert signal.peak_value == 120.0
        assert signal.peak_date == date(2026, 10, 10)
        assert signal.threshold == 100
        assert signal.days_over == [date(2026, 10, 9), date(2026, 10, 10)]

    def test_window_spans_first_to_last_day_over_the_lowest_threshold(self) -> None:
        days = [
            day(8, precipitation_mm=55.0),
            day(9),
            day(10, precipitation_mm=70.0),
            day(11),
        ]

        (signal,) = screen(days, "Punjab", [RAIN])

        assert signal.onset == date(2026, 10, 8)
        assert signal.expires == date(2026, 10, 10)

    def test_each_hazard_is_screened_separately(self) -> None:
        days = [day(8, precipitation_mm=160.0, temperature_max_c=46.0)]

        signals = screen(days, "Punjab", [RAIN, HEAT])

        assert {(s.hazard, s.level) for s in signals} == {
            ("heavy_rain", "extreme"),
            ("heatwave", "severe"),
        }

    def test_missing_values_are_ignored(self) -> None:
        days = [day(8, precipitation_mm=None), day(9, precipitation_mm=None)]

        assert screen(days, "Punjab", [RAIN]) == []

    def test_province_thresholds_replace_the_national_ones(self) -> None:
        days = [day(8, temperature_max_c=39.0)]

        assert screen(days, "Punjab", [HEAT]) == []
        (signal,) = screen(days, "Gilgit Baltistan", [HEAT])
        assert signal.level == "severe"
        assert signal.threshold == 38


class TestThresholdConfiguration:
    """Test cases for the threshold configuration file"""

    def test_packaged_file_defines_all_supported_hazards(self) -> None:
        rules = {rule.hazard: rule for rule in load_rules()}

        assert set(rules) == {
            "heavy_rain",
            "heatwave",
            "strong_wind",
            "heavy_snow",
            "poor_air_quality",
        }
        assert rules["heavy_rain"].levels == {
            "moderate": 50,
            "severe": 100,
            "extreme": 150,
        }

    def test_levels_must_increase(self) -> None:
        config = {
            "version": 1,
            "hazards": {
                "heavy_rain": {
                    "source": "test",
                    "metric": "precipitation_mm",
                    "unit": "mm",
                    "levels": {"moderate": 100, "severe": 50, "extreme": 150},
                }
            },
        }

        with pytest.raises(ValidationError, match="increase"):
            parse_rules(config)

    def test_metric_must_be_a_forecast_value(self) -> None:
        config = {
            "version": 1,
            "hazards": {
                "locusts": {
                    "source": "test",
                    "metric": "swarm_density",
                    "unit": "per km²",
                    "levels": {"moderate": 1, "severe": 2, "extreme": 3},
                }
            },
        }

        with pytest.raises(ValidationError, match="swarm_density"):
            parse_rules(config)


PACKAGED = Path(__file__).parents[1] / "src/ews/screening/data/thresholds.yaml"
# Change both when thresholds.yaml changes: bump its ``version`` and record the new
# hash here, so no value can change without a reviewed version bump
RECORDED = (
    1,
    "04c6d405bcc4a5d23dafe475dc2a079437ed979c9a005b270c0a167154813b2f",
)


def _rule(**overrides: object) -> dict[str, Any]:
    rule: dict[str, Any] = {
        "source": "test",
        "metric": "precipitation_mm",
        "unit": "mm",
        "levels": {"moderate": 50, "severe": 100, "extreme": 150},
    }
    return rule | overrides


class TestThresholdVersion:
    def test_a_file_without_a_version_is_refused(self) -> None:
        with pytest.raises(ValueError, match="version"):
            parse_rules({"hazards": {"heavy_rain": _rule()}})

    def test_a_hazard_without_a_source_is_refused(self) -> None:
        config = {"version": 1, "hazards": {"heavy_rain": _rule(source=" ")}}

        with pytest.raises(ValueError, match="heavy_rain needs a source"):
            parse_rules(config)

    def test_the_packaged_file_has_a_version_and_every_source(self) -> None:
        assert thresholds_version() == RECORDED[0]
        assert len(load_rules()) == 5

    def test_the_file_changes_only_with_its_version(self) -> None:
        # Line endings differ between checkouts, so hash the normalised text
        text = b"\n".join(PACKAGED.read_bytes().splitlines()) + b"\n"
        digest = hashlib.sha256(text).hexdigest()

        assert (thresholds_version(), digest) == RECORDED
