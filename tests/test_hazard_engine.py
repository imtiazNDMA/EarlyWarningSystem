"""Golden tests for the deterministic hazard engine.

Covers boundary conditions (below/at/above thresholds), multi-day
duration, missing data, and seasonal scenarios for Pakistan.
"""

from datetime import UTC, datetime

from domain.forecast import (
    DataQualityReport,
    DataStatus,
    ForecastRun,
    Location,
)
from domain.hazard import (
    Certainty,
    DataSufficiency,
    HazardType,
    Severity,
    Urgency,
)
from hazards import HazardEngine, default_engine
from hazards.base import RuleContext
from hazards.heat import ExtremeColdRule, ExtremeHeatRule
from hazards.lead_time import LeadTimePolicy
from hazards.rain import FlashFloodProxyRule, HeavyRainRule
from hazards.snow import SnowRule
from hazards.visibility import FogRule
from hazards.wind import ThunderstormRule, WindRule

NOW = datetime(2026, 9, 18, 6, tzinfo=UTC)
LAHORE = Location("PK-PB-LHE", "PUNJAB", "LAHORE", 31.5204, 74.3587)
KARACHI = Location("PK-SD-KEC", "SINDH", "KARACHI", 24.8607, 67.0011)
HUNZA = Location("PK-GB-HUN", "GB", "HUNZA", 36.3167, 74.65)


def _make_run(
    daily: dict | None = None,
    hourly: dict | None = None,
    location: Location = LAHORE,
    checksum: str = "test-checksum",
) -> ForecastRun:
    payload: dict = {}
    if daily is not None:
        payload["daily"] = daily
    if hourly is not None:
        payload["hourly"] = hourly
    return ForecastRun(
        run_id=f"run-{checksum}",
        provider="open-meteo",
        location=location,
        requested_days=3,
        retrieved_at=NOW,
        fresh_until=NOW,
        usable_until=NOW,
        payload=payload,
        quality=DataQualityReport(DataStatus.FRESH, 3, 3),
        checksum=checksum,
        source_url="https://api.open-meteo.com/v1/forecast",
    )


def _ctx(run: ForecastRun, lead_time_hours: float = 0.0) -> RuleContext:
    return RuleContext(
        run=run,
        location=run.location,
        now=NOW,
        lead_time_hours=lead_time_hours,
        ensemble=None,
    )


class TestExtremeHeatRule:
    def test_below_advisory_no_trigger(self):
        rule = ExtremeHeatRule()
        run = _make_run(
            daily={
                "time": ["2026-09-18", "2026-09-19", "2026-09-20"],
                "temperature_2m_max": [35.0, 36.0, 37.0],
                "temperature_2m_min": [22.0, 23.0, 24.0],
            }
        )
        result = rule.evaluate(_ctx(run))
        assert result.triggered is False

    def test_at_advisory_threshold_triggers(self):
        rule = ExtremeHeatRule()
        run = _make_run(
            daily={
                "time": ["2026-09-18", "2026-09-19", "2026-09-20"],
                "temperature_2m_max": [38.0, 36.0, 35.0],
                "temperature_2m_min": [22.0, 23.0, 24.0],
            }
        )
        result = rule.evaluate(_ctx(run))
        assert result.triggered is True
        assert result.severity == Severity.ADVISORY

    def test_above_advisory_below_warning(self):
        rule = ExtremeHeatRule()
        run = _make_run(
            daily={
                "time": ["2026-09-18", "2026-09-19", "2026-09-20"],
                "temperature_2m_max": [40.0, 35.0, 34.0],
                "temperature_2m_min": [22.0, 23.0, 24.0],
            }
        )
        result = rule.evaluate(_ctx(run))
        assert result.triggered is True
        assert result.severity == Severity.ADVISORY

    def test_at_warning_threshold(self):
        rule = ExtremeHeatRule()
        run = _make_run(
            daily={
                "time": ["2026-09-18", "2026-09-19", "2026-09-20"],
                "temperature_2m_max": [43.0, 35.0, 34.0],
                "temperature_2m_min": [25.0, 26.0, 27.0],
            }
        )
        result = rule.evaluate(_ctx(run))
        assert result.triggered is True
        assert result.severity == Severity.WARNING

    def test_at_severe_threshold(self):
        rule = ExtremeHeatRule()
        run = _make_run(
            daily={
                "time": ["2026-09-18", "2026-09-19", "2026-09-20"],
                "temperature_2m_max": [47.0, 35.0, 34.0],
                "temperature_2m_min": [25.0, 26.0, 27.0],
            }
        )
        result = rule.evaluate(_ctx(run))
        assert result.triggered is True
        assert result.severity == Severity.SEVERE

    def test_at_extreme_threshold(self):
        rule = ExtremeHeatRule()
        run = _make_run(
            daily={
                "time": ["2026-09-18", "2026-09-19", "2026-09-20"],
                "temperature_2m_max": [50.0, 49.0, 48.0],
                "temperature_2m_min": [30.0, 31.0, 32.0],
            }
        )
        result = rule.evaluate(_ctx(run))
        assert result.triggered is True
        assert result.severity == Severity.EXTREME

    def test_heat_wave_escalation(self):
        rule = ExtremeHeatRule()
        run = _make_run(
            daily={
                "time": [f"2026-09-{d:02d}" for d in range(18, 23)],
                "temperature_2m_max": [39.0, 40.0, 41.0, 39.5, 40.5],
                "temperature_2m_min": [25.0, 26.0, 27.0, 25.5, 26.5],
            }
        )
        result = rule.evaluate(_ctx(run))
        assert result.triggered is True
        assert result.severity.rank > Severity.ADVISORY.rank
        assert any("heat wave" in n for n in result.notes)

    def test_no_overnight_relief_escalation(self):
        rule = ExtremeHeatRule()
        run = _make_run(
            daily={
                "time": ["2026-09-18", "2026-09-19", "2026-09-20"],
                "temperature_2m_max": [40.0, 39.0, 38.5],
                "temperature_2m_min": [29.0, 30.0, 28.5],
            }
        )
        result = rule.evaluate(_ctx(run))
        assert result.triggered is True
        assert result.severity.rank > Severity.ADVISORY.rank
        assert any("no overnight relief" in n for n in result.notes)

    def test_missing_max_temperature_insufficient(self):
        rule = ExtremeHeatRule()
        run = _make_run(daily={"time": ["2026-09-18"]})
        result = rule.evaluate(_ctx(run))
        assert result.triggered is False
        assert result.data_sufficiency == DataSufficiency.INSUFFICIENT

    def test_all_null_max_temperature_insufficient(self):
        rule = ExtremeHeatRule()
        run = _make_run(
            daily={
                "time": ["2026-09-18", "2026-09-19"],
                "temperature_2m_max": [None, None],
            }
        )
        result = rule.evaluate(_ctx(run))
        assert result.triggered is False
        assert result.data_sufficiency == DataSufficiency.INSUFFICIENT

    def test_missing_apparent_temperature_partial(self):
        rule = ExtremeHeatRule()
        run = _make_run(
            daily={
                "time": ["2026-09-18", "2026-09-19", "2026-09-20"],
                "temperature_2m_max": [42.0, 41.0, 40.0],
                "temperature_2m_min": [25.0, 26.0, 27.0],
            }
        )
        result = rule.evaluate(_ctx(run))
        assert result.triggered is True
        assert result.data_sufficiency == DataSufficiency.PARTIAL

    def test_evidence_contains_correct_values(self):
        rule = ExtremeHeatRule()
        run = _make_run(
            daily={
                "time": [f"2026-09-{day:02d}" for day in range(18, 24)],
                "temperature_2m_max": [45.0, 44.0, 43.0, 42.0, 41.0, 40.0],
                "temperature_2m_min": [28.0, 29.0, 30.0, 27.0, 26.0, 25.0],
            }
        )
        result = rule.evaluate(_ctx(run))
        assert result.triggered is True
        assert len(result.evidence) >= 1
        tmax_ev = [e for e in result.evidence if e.field == "temperature_2m_max"]
        assert tmax_ev[0].value == 45.0
        assert tmax_ev[0].unit == "degC"
        assert tmax_ev[0].exceeded is True


class TestExtremeColdRule:
    def test_below_advisory_no_trigger(self):
        rule = ExtremeColdRule()
        run = _make_run(
            daily={
                "time": ["2026-01-15", "2026-01-16"],
                "temperature_2m_min": [-3.0, -2.0],
            }
        )
        result = rule.evaluate(_ctx(run))
        assert result.triggered is False

    def test_at_advisory_threshold(self):
        rule = ExtremeColdRule()
        run = _make_run(
            daily={
                "time": ["2026-01-15", "2026-01-16"],
                "temperature_2m_min": [-5.0, -4.0],
            }
        )
        result = rule.evaluate(_ctx(run))
        assert result.triggered is True
        assert result.severity == Severity.ADVISORY

    def test_at_warning_threshold(self):
        rule = ExtremeColdRule()
        run = _make_run(
            daily={
                "time": ["2026-01-15", "2026-01-16"],
                "temperature_2m_min": [-10.0, -8.0],
            }
        )
        result = rule.evaluate(_ctx(run))
        assert result.triggered is True
        assert result.severity == Severity.WARNING

    def test_at_severe_threshold(self):
        rule = ExtremeColdRule()
        run = _make_run(
            daily={
                "time": ["2026-01-15", "2026-01-16"],
                "temperature_2m_min": [-15.0, -12.0],
            }
        )
        result = rule.evaluate(_ctx(run))
        assert result.triggered is True
        assert result.severity == Severity.SEVERE

    def test_wind_chill_escalation(self):
        rule = ExtremeColdRule()
        run = _make_run(
            daily={
                "time": ["2026-01-15", "2026-01-16"],
                "temperature_2m_min": [-8.0, -7.0],
            },
            hourly={
                "time": [f"2026-01-15T{h:02d}:00" for h in range(24)],
                "wind_speed_10m": [30.0] * 24,
            },
        )
        result = rule.evaluate(_ctx(run))
        assert result.triggered is True
        assert result.severity.rank >= Severity.ADVISORY.rank

    def test_missing_min_temperature_insufficient(self):
        rule = ExtremeColdRule()
        run = _make_run(daily={"time": ["2026-01-15"]})
        result = rule.evaluate(_ctx(run))
        assert result.triggered is False
        assert result.data_sufficiency == DataSufficiency.INSUFFICIENT


class TestHeavyRainRule:
    def test_below_advisory_no_trigger(self):
        rule = HeavyRainRule()
        run = _make_run(
            hourly={
                "time": [f"2026-07-15T{h:02d}:00" for h in range(24)],
                "precipitation": [5.0] * 24,
            },
            daily={
                "time": ["2026-07-15", "2026-07-16"],
                "precipitation_sum": [30.0, 25.0],
            },
        )
        result = rule.evaluate(_ctx(run))
        assert result.triggered is False

    def test_hourly_advisory_trigger(self):
        rule = HeavyRainRule()
        run = _make_run(
            hourly={
                "time": [f"2026-07-15T{h:02d}:00" for h in range(24)],
                "precipitation": [20.0] * 24,
            }
        )
        result = rule.evaluate(_ctx(run))
        assert result.triggered is True
        assert result.severity == Severity.ADVISORY

    def test_hourly_warning_trigger(self):
        rule = HeavyRainRule()
        run = _make_run(
            hourly={
                "time": [f"2026-07-15T{h:02d}:00" for h in range(24)],
                "precipitation": [50.0] * 24,
            }
        )
        result = rule.evaluate(_ctx(run))
        assert result.triggered is True
        assert result.severity == Severity.WARNING

    def test_hourly_severe_trigger(self):
        rule = HeavyRainRule()
        run = _make_run(
            hourly={
                "time": [f"2026-07-15T{h:02d}:00" for h in range(24)],
                "precipitation": [100.0] * 24,
            }
        )
        result = rule.evaluate(_ctx(run))
        assert result.triggered is True
        assert result.severity == Severity.SEVERE

    def test_daily_accumulation_trigger(self):
        rule = HeavyRainRule()
        run = _make_run(
            daily={
                "time": ["2026-07-15", "2026-07-16"],
                "precipitation_sum": [120.0, 80.0],
            }
        )
        result = rule.evaluate(_ctx(run))
        assert result.triggered is True
        assert result.severity == Severity.WARNING

    def test_missing_precipitation_insufficient(self):
        rule = HeavyRainRule()
        run = _make_run()
        result = rule.evaluate(_ctx(run))
        assert result.triggered is False
        assert result.data_sufficiency == DataSufficiency.INSUFFICIENT

    def test_all_null_precipitation_partial(self):
        rule = HeavyRainRule()
        run = _make_run(
            hourly={
                "time": [f"2026-07-15T{h:02d}:00" for h in range(24)],
                "precipitation": [None] * 24,
            }
        )
        result = rule.evaluate(_ctx(run))
        assert result.triggered is False
        assert result.data_sufficiency == DataSufficiency.PARTIAL


class TestFlashFloodProxyRule:
    def test_high_intensity_low_accumulation_no_trigger(self):
        rule = FlashFloodProxyRule()
        run = _make_run(
            hourly={
                "time": [f"2026-07-15T{h:02d}:00" for h in range(24)],
                "precipitation": [60.0] * 24,
            },
            daily={
                "time": ["2026-07-15"],
                "precipitation_sum": [30.0],
            },
        )
        result = rule.evaluate(_ctx(run))
        assert result.triggered is False

    def test_low_intensity_high_accumulation_no_trigger(self):
        rule = FlashFloodProxyRule()
        run = _make_run(
            hourly={
                "time": [f"2026-07-15T{h:02d}:00" for h in range(24)],
                "precipitation": [5.0] * 24,
            },
            daily={
                "time": ["2026-07-15"],
                "precipitation_sum": [150.0],
            },
        )
        result = rule.evaluate(_ctx(run))
        assert result.triggered is False

    def test_both_high_triggers(self):
        rule = FlashFloodProxyRule()
        run = _make_run(
            hourly={
                "time": [f"2026-07-15T{h:02d}:00" for h in range(24)],
                "precipitation": [60.0] * 24,
            },
            daily={
                "time": ["2026-07-15"],
                "precipitation_sum": [150.0],
            },
        )
        result = rule.evaluate(_ctx(run))
        assert result.triggered is True
        assert result.severity == Severity.WARNING

    def test_extreme_both_severe(self):
        rule = FlashFloodProxyRule()
        run = _make_run(
            hourly={
                "time": [f"2026-07-15T{h:02d}:00" for h in range(24)],
                "precipitation": [120.0] * 24,
            },
            daily={
                "time": ["2026-07-15"],
                "precipitation_sum": [250.0],
            },
        )
        result = rule.evaluate(_ctx(run))
        assert result.triggered is True
        assert result.severity == Severity.SEVERE

    def test_missing_data_insufficient(self):
        rule = FlashFloodProxyRule()
        run = _make_run(
            hourly={
                "time": [f"2026-07-15T{h:02d}:00" for h in range(24)],
                "precipitation": [60.0] * 24,
            }
        )
        result = rule.evaluate(_ctx(run))
        assert result.triggered is False
        assert result.data_sufficiency == DataSufficiency.INSUFFICIENT


class TestWindRule:
    def test_below_advisory_no_trigger(self):
        rule = WindRule()
        run = _make_run(
            hourly={
                "time": [f"2026-05-15T{h:02d}:00" for h in range(24)],
                "wind_gusts_10m": [30.0] * 24,
                "wind_speed_10m": [20.0] * 24,
            }
        )
        result = rule.evaluate(_ctx(run))
        assert result.triggered is False

    def test_gust_advisory_trigger(self):
        rule = WindRule()
        run = _make_run(
            hourly={
                "time": [f"2026-05-15T{h:02d}:00" for h in range(24)],
                "wind_gusts_10m": [50.0] * 24,
            }
        )
        result = rule.evaluate(_ctx(run))
        assert result.triggered is True
        assert result.severity == Severity.ADVISORY

    def test_gust_warning_trigger(self):
        rule = WindRule()
        run = _make_run(
            hourly={
                "time": [f"2026-05-15T{h:02d}:00" for h in range(24)],
                "wind_gusts_10m": [75.0] * 24,
            }
        )
        result = rule.evaluate(_ctx(run))
        assert result.triggered is True
        assert result.severity == Severity.WARNING

    def test_gust_severe_trigger(self):
        rule = WindRule()
        run = _make_run(
            hourly={
                "time": [f"2026-05-15T{h:02d}:00" for h in range(24)],
                "wind_gusts_10m": [100.0] * 24,
            }
        )
        result = rule.evaluate(_ctx(run))
        assert result.triggered is True
        assert result.severity == Severity.SEVERE

    def test_missing_wind_insufficient(self):
        rule = WindRule()
        run = _make_run()
        result = rule.evaluate(_ctx(run))
        assert result.triggered is False
        assert result.data_sufficiency == DataSufficiency.INSUFFICIENT


class TestThunderstormRule:
    def test_gusts_without_rain_no_trigger(self):
        rule = ThunderstormRule()
        run = _make_run(
            hourly={
                "time": [f"2026-06-15T{h:02d}:00" for h in range(24)],
                "wind_gusts_10m": [60.0] * 24,
            }
        )
        result = rule.evaluate(_ctx(run))
        assert result.triggered is False

    def test_rain_without_gusts_no_trigger(self):
        rule = ThunderstormRule()
        run = _make_run(
            hourly={
                "time": [f"2026-06-15T{h:02d}:00" for h in range(24)],
                "precipitation": [10.0] * 24,
            }
        )
        result = rule.evaluate(_ctx(run))
        assert result.triggered is False

    def test_both_present_triggers(self):
        rule = ThunderstormRule()
        run = _make_run(
            hourly={
                "time": [f"2026-06-15T{h:02d}:00" for h in range(24)],
                "wind_gusts_10m": [60.0] * 24,
                "precipitation": [10.0] * 24,
            }
        )
        result = rule.evaluate(_ctx(run))
        assert result.triggered is True
        assert result.severity == Severity.ADVISORY

    def test_strong_gusts_heavy_rain_warning(self):
        rule = ThunderstormRule()
        run = _make_run(
            hourly={
                "time": [f"2026-06-15T{h:02d}:00" for h in range(24)],
                "wind_gusts_10m": [80.0] * 24,
                "precipitation": [30.0] * 24,
            }
        )
        result = rule.evaluate(_ctx(run))
        assert result.triggered is True
        assert result.severity == Severity.WARNING


class TestSnowRule:
    def test_below_advisory_no_trigger(self):
        rule = SnowRule()
        run = _make_run(
            daily={
                "time": ["2026-01-15", "2026-01-16"],
                "snowfall_sum": [3.0, 2.0],
            }
        )
        result = rule.evaluate(_ctx(run))
        assert result.triggered is False

    def test_at_advisory_threshold(self):
        rule = SnowRule()
        run = _make_run(
            daily={
                "time": ["2026-01-15", "2026-01-16"],
                "snowfall_sum": [5.0, 4.0],
            }
        )
        result = rule.evaluate(_ctx(run))
        assert result.triggered is True
        assert result.severity == Severity.ADVISORY

    def test_at_warning_threshold(self):
        rule = SnowRule()
        run = _make_run(
            daily={
                "time": ["2026-01-15", "2026-01-16"],
                "snowfall_sum": [15.0, 12.0],
            }
        )
        result = rule.evaluate(_ctx(run))
        assert result.triggered is True
        assert result.severity == Severity.WARNING

    def test_at_severe_threshold(self):
        rule = SnowRule()
        run = _make_run(
            daily={
                "time": ["2026-01-15", "2026-01-16"],
                "snowfall_sum": [30.0, 25.0],
            }
        )
        result = rule.evaluate(_ctx(run))
        assert result.triggered is True
        assert result.severity == Severity.SEVERE

    def test_missing_snowfall_insufficient(self):
        rule = SnowRule()
        run = _make_run(daily={"time": ["2026-01-15"]})
        result = rule.evaluate(_ctx(run))
        assert result.triggered is False
        assert result.data_sufficiency == DataSufficiency.INSUFFICIENT


class TestFogRule:
    def test_above_advisory_no_trigger(self):
        rule = FogRule()
        run = _make_run(
            hourly={
                "time": [f"2026-11-15T{h:02d}:00" for h in range(24)],
                "visibility": [5000.0] * 24,
            }
        )
        result = rule.evaluate(_ctx(run))
        assert result.triggered is False

    def test_at_advisory_threshold(self):
        rule = FogRule()
        run = _make_run(
            hourly={
                "time": [f"2026-11-15T{h:02d}:00" for h in range(24)],
                "visibility": [1000.0] * 24,
            }
        )
        result = rule.evaluate(_ctx(run))
        assert result.triggered is True
        assert result.severity == Severity.ADVISORY

    def test_at_warning_threshold(self):
        rule = FogRule()
        run = _make_run(
            hourly={
                "time": [f"2026-11-15T{h:02d}:00" for h in range(24)],
                "visibility": [500.0] * 24,
            }
        )
        result = rule.evaluate(_ctx(run))
        assert result.triggered is True
        assert result.severity == Severity.WARNING

    def test_at_severe_threshold(self):
        rule = FogRule()
        run = _make_run(
            hourly={
                "time": [f"2026-11-15T{h:02d}:00" for h in range(24)],
                "visibility": [200.0] * 24,
            }
        )
        result = rule.evaluate(_ctx(run))
        assert result.triggered is True
        assert result.severity == Severity.SEVERE

    def test_missing_visibility_insufficient(self):
        rule = FogRule()
        run = _make_run()
        result = rule.evaluate(_ctx(run))
        assert result.triggered is False
        assert result.data_sufficiency == DataSufficiency.INSUFFICIENT


class TestLeadTimePolicy:
    def test_immediate_urgency(self):
        policy = LeadTimePolicy()
        assert policy.urgency_for(3.0) == Urgency.IMMEDIATE
        assert policy.urgency_for(6.0) == Urgency.IMMEDIATE

    def test_early_urgency(self):
        policy = LeadTimePolicy()
        assert policy.urgency_for(12.0) == Urgency.EARLY
        assert policy.urgency_for(24.0) == Urgency.EARLY

    def test_later_urgency(self):
        policy = LeadTimePolicy()
        assert policy.urgency_for(48.0) == Urgency.LATER
        assert policy.urgency_for(72.0) == Urgency.LATER

    def test_outlook_urgency(self):
        policy = LeadTimePolicy()
        assert policy.urgency_for(120.0) == Urgency.OUTLOOK
        assert policy.urgency_for(360.0) == Urgency.OUTLOOK
        assert policy.urgency_for(500.0) == Urgency.OUTLOOK

    def test_no_demotion_within_72h(self):
        policy = LeadTimePolicy()
        assert policy.certainty_demotion(24.0) == 0
        assert policy.certainty_demotion(72.0) == 0

    def test_one_level_demotion_72_168h(self):
        policy = LeadTimePolicy()
        assert policy.certainty_demotion(120.0) == 1
        assert policy.certainty_demotion(168.0) == 1

    def test_two_level_demotion_beyond_168h(self):
        policy = LeadTimePolicy()
        assert policy.certainty_demotion(200.0) == 2
        assert policy.certainty_demotion(360.0) == 2

    def test_certainty_capped_at_moderate_beyond_168h(self):
        policy = LeadTimePolicy()
        result = policy.cap_certainty(200.0, Certainty.VERY_HIGH)
        assert result == Certainty.MODERATE

    def test_certainty_not_capped_within_168h(self):
        policy = LeadTimePolicy()
        result = policy.cap_certainty(120.0, Certainty.VERY_HIGH)
        assert result == Certainty.HIGH


class TestHazardEngine:
    def test_engine_produces_findings_for_extreme_heat(self):
        engine = default_engine()
        run = _make_run(
            daily={
                "time": ["2026-09-18", "2026-09-19", "2026-09-20"],
                "temperature_2m_max": [48.0, 47.0, 46.0],
                "temperature_2m_min": [30.0, 31.0, 32.0],
            }
        )
        findings = engine.evaluate(run, NOW)
        heat_findings = [
            f for f in findings if f.hazard_type == HazardType.EXTREME_HEAT
        ]
        assert len(heat_findings) == 3
        assert [finding.onset.date().isoformat() for finding in heat_findings] == [
            "2026-09-18",
            "2026-09-19",
            "2026-09-20",
        ]
        assert heat_findings[0].severity == Severity.EXTREME
        assert all(finding.fingerprint for finding in heat_findings)
        assert all(finding.rule_version == "1.0.0" for finding in heat_findings)

    def test_engine_no_findings_for_mild_weather(self):
        engine = default_engine()
        run = _make_run(
            daily={
                "time": ["2026-09-18", "2026-09-19", "2026-09-20"],
                "temperature_2m_max": [28.0, 29.0, 30.0],
                "temperature_2m_min": [20.0, 21.0, 22.0],
            },
            hourly={
                "time": [f"2026-09-18T{h:02d}:00" for h in range(24)],
                "precipitation": [0.0] * 24,
                "wind_gusts_10m": [10.0] * 24,
                "visibility": [10000.0] * 24,
            },
        )
        findings = engine.evaluate(run, NOW)
        assert len(findings) == 0

    def test_engine_finding_serialization_roundtrip(self):
        engine = default_engine()
        run = _make_run(
            daily={
                "time": ["2026-09-18", "2026-09-19", "2026-09-20"],
                "temperature_2m_max": [45.0, 44.0, 43.0],
                "temperature_2m_min": [28.0, 29.0, 30.0],
            }
        )
        findings = engine.evaluate(run, NOW)
        heat = [f for f in findings if f.hazard_type == HazardType.EXTREME_HEAT][0]
        doc = heat.to_document()
        from domain.hazard import HazardFinding

        restored = HazardFinding.from_document(doc)
        assert restored.finding_id == heat.finding_id
        assert restored.severity == heat.severity
        assert restored.certainty == heat.certainty
        assert restored.urgency == heat.urgency
        assert restored.fingerprint == heat.fingerprint
        assert len(restored.evidence) == len(heat.evidence)

    def test_engine_deterministic_replay(self):
        engine = default_engine()
        run = _make_run(
            daily={
                "time": ["2026-09-18", "2026-09-19", "2026-09-20"],
                "temperature_2m_max": [45.0, 44.0, 43.0],
                "temperature_2m_min": [28.0, 29.0, 30.0],
            }
        )
        findings_1 = engine.evaluate(run, NOW)
        findings_2 = engine.evaluate(run, NOW)
        assert len(findings_1) == len(findings_2)
        for f1, f2 in zip(findings_1, findings_2, strict=True):
            assert f1.fingerprint == f2.fingerprint
            assert f1.severity == f2.severity
            assert f1.certainty == f2.certainty
            assert f1.urgency == f2.urgency

    def test_engine_lead_time_affects_urgency(self):
        engine = default_engine()
        run = _make_run(
            daily={
                "time": [f"2026-09-{day:02d}" for day in range(18, 24)],
                "temperature_2m_max": [45.0, 44.0, 43.0, 42.0, 41.0, 40.0],
                "temperature_2m_min": [28.0, 29.0, 30.0, 27.0, 26.0, 25.0],
            }
        )
        findings_day0 = engine.evaluate_for_day(run, 0, NOW)
        findings_day5 = engine.evaluate_for_day(run, 5, NOW)
        heat_d0 = [f for f in findings_day0 if f.hazard_type == HazardType.EXTREME_HEAT]
        heat_d5 = [f for f in findings_day5 if f.hazard_type == HazardType.EXTREME_HEAT]
        assert heat_d0[0].urgency == Urgency.IMMEDIATE
        assert heat_d5[0].urgency == Urgency.OUTLOOK
        assert heat_d5[0].certainty.rank <= heat_d0[0].certainty.rank

    def test_day_evaluation_uses_only_requested_day(self):
        engine = HazardEngine(rules=[ExtremeHeatRule()])
        run = _make_run(
            daily={
                "time": ["2026-09-18", "2026-09-19"],
                "temperature_2m_max": [50.0, 25.0],
                "temperature_2m_min": [30.0, 18.0],
            },
            hourly={
                "time": [
                    "2026-09-18T12:00",
                    "2026-09-19T12:00",
                ],
                "apparent_temperature": [55.0, 26.0],
                "relative_humidity_2m": [80.0, 40.0],
            },
        )

        assert engine.evaluate_for_day(run, 1, NOW) == []

    def test_full_evaluation_returns_only_triggering_day(self):
        engine = HazardEngine(rules=[ExtremeHeatRule()])
        run = _make_run(
            daily={
                "time": ["2026-09-18", "2026-09-19"],
                "temperature_2m_max": [50.0, 25.0],
                "temperature_2m_min": [30.0, 18.0],
            }
        )

        findings = engine.evaluate(run, NOW)

        assert len(findings) == 1
        assert findings[0].onset.isoformat() == "2026-09-18T00:00:00+05:00"
        assert findings[0].expiry.isoformat() == "2026-09-19T00:00:00+05:00"

    def test_day_evaluation_timing_comes_from_hourly_evidence(self):
        engine = HazardEngine(rules=[WindRule()])
        run = _make_run(
            daily={
                "time": ["2026-09-18", "2026-09-19"],
                "temperature_2m_max": [30.0, 30.0],
            },
            hourly={
                "time": [
                    "2026-09-18T12:00",
                    "2026-09-19T15:00",
                ],
                "wind_gusts_10m": [20.0, 80.0],
                "wind_speed_10m": [10.0, 30.0],
            },
        )

        finding = engine.evaluate_for_day(run, 1, NOW)[0]

        assert finding.onset.isoformat() == "2026-09-19T15:00:00+05:00"
        assert finding.expiry.isoformat() == "2026-09-19T16:00:00+05:00"
        assert finding.lead_time_hours == 13.0

    def test_null_values_do_not_shift_evidence_timestamp(self):
        engine = HazardEngine(rules=[WindRule()])
        run = _make_run(
            daily={"time": ["2026-09-18"]},
            hourly={
                "time": ["2026-09-18T10:00", "2026-09-18T11:00"],
                "wind_gusts_10m": [None, 80.0],
            },
        )

        finding = engine.evaluate_for_day(run, 0, NOW)[0]

        assert finding.evidence[0].timestamp == "2026-09-18T11:00"

    def test_day_evaluation_rejects_out_of_range_index(self):
        import pytest

        engine = HazardEngine(rules=[ExtremeHeatRule()])
        run = _make_run(
            daily={
                "time": ["2026-09-18"],
                "temperature_2m_max": [40.0],
            }
        )

        with pytest.raises(IndexError, match="forecast day index out of range"):
            engine.evaluate_for_day(run, 1, NOW)

    def test_engine_multiple_hazards_co_occur(self):
        engine = default_engine()
        run = _make_run(
            daily={
                "time": ["2026-07-15", "2026-07-16"],
                "temperature_2m_max": [35.0, 34.0],
                "temperature_2m_min": [25.0, 24.0],
                "precipitation_sum": [120.0, 80.0],
            },
            hourly={
                "time": [f"2026-07-15T{h:02d}:00" for h in range(24)],
                "precipitation": [60.0] * 24,
                "wind_gusts_10m": [80.0] * 24,
                "visibility": [2000.0] * 24,
            },
        )
        findings = engine.evaluate(run, NOW)
        types = {f.hazard_type for f in findings}
        assert HazardType.HEAVY_RAIN in types
        assert HazardType.WIND in types
        assert HazardType.FLASH_FLOOD_PROXY in types

    def test_engine_empty_rules_no_findings(self):
        engine = HazardEngine(rules=[])
        run = _make_run(
            daily={
                "time": ["2026-09-18"],
                "temperature_2m_max": [50.0],
            }
        )
        findings = engine.evaluate(run, NOW)
        assert findings == []

    def test_engine_register_rule_dynamically(self):
        engine = HazardEngine(rules=[])
        engine.register(ExtremeHeatRule())
        run = _make_run(
            daily={
                "time": ["2026-09-18", "2026-09-19", "2026-09-20"],
                "temperature_2m_max": [45.0, 44.0, 43.0],
                "temperature_2m_min": [28.0, 29.0, 30.0],
            }
        )
        findings = engine.evaluate(run, NOW)
        assert len(findings) == 3
        assert all(
            finding.hazard_type == HazardType.EXTREME_HEAT
            for finding in findings
        )
