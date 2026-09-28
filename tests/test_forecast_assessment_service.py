from datetime import UTC, datetime

import pytest

from domain.hazard import Certainty, HazardType, Severity, Urgency
from domain.warning import WarningStatus, WarningVersion
from services.forecast_assessment_service import ForecastAssessmentService


def _forecast() -> dict:
    return {
        "daily": {
            "time": ["2026-09-25", "2026-09-26", "2026-09-27"],
            "temperature_2m_max": [31, 34, 32],
            "temperature_2m_min": [20, 22, 21],
            "precipitation_sum": [0, 8, 2],
            "precipitation_probability_max": [10, 70, 30],
            "windspeed_10m_max": [20, 35, 25],
            "windgusts_10m_max": [30, 55, 40],
            "weathercode": [1, 61, 3],
            "snowfall_sum": [0, 0, 0],
            "uv_index_max": [7, 5, 6],
        }
    }


def _warning() -> WarningVersion:
    return WarningVersion(
        event_id="warning-1",
        version=1,
        status=WarningStatus.CANDIDATE,
        finding_id="finding-1",
        finding_fingerprint="fingerprint-1",
        hazard_type=HazardType.HEAVY_RAIN,
        severity=Severity.SEVERE,
        certainty=Certainty.HIGH,
        urgency=Urgency.IMMEDIATE,
        location_id="PK:PUNJAB:LAHORE",
        onset=datetime(2026, 9, 26, 6, tzinfo=UTC),
        expiry=datetime(2026, 9, 27, 6, tzinfo=UTC),
        source_run_ids=("run-1",),
        rule_version="rain-1.0.0",
        evidence=(),
        dedupe_fingerprint="fingerprint-1",
        created_at=datetime(2026, 9, 25, 5, tzinfo=UTC),
        created_by="hazard-workflow",
    )


def test_complete_forecast_without_findings_explicitly_reports_no_imminent_threat():
    assessment = ForecastAssessmentService().assess(
        {"LAHORE": _forecast()}, [], expected_days=3
    )

    assert assessment.range_start == "2026-09-25"
    assert assessment.range_end == "2026-09-27"
    assert assessment.threat_status == "no_imminent_threat_identified"
    assert "No imminent weather-related threat was identified" in (
        assessment.threat_statement
    )
    district = assessment.districts[0]
    assert district.threat_status == "no_imminent_threat_identified"
    assert "31 and 34 °C" in district.forecast_summary
    assert "10 mm" in district.forecast_summary
    assert "70%" in district.forecast_summary
    assert "55 km/h" in district.forecast_summary
    assert "zero risk" in assessment.threat_statement


def test_hazard_finding_explains_possible_disaster_conversion_without_claiming_impact():
    assessment = ForecastAssessmentService().assess(
        {"LAHORE": _forecast()}, [_warning()], expected_days=3
    )

    assert assessment.threat_status == "threat_identified"
    district = assessment.districts[0]
    assert district.hazard_count == 1
    assert "severe heavy rain" in district.threat_statement
    assert "may become a weather-related disaster" in district.threat_statement
    assert "not a confirmed impact report" in district.threat_statement


def test_incomplete_forecast_cannot_produce_no_threat_statement():
    with pytest.raises(ValueError, match="daily time"):
        ForecastAssessmentService().assess(
            {"LAHORE": {"daily": {}}}, [], expected_days=1
        )


def test_shorter_than_requested_horizon_cannot_produce_no_threat_statement():
    with pytest.raises(ValueError, match="1 of 3 requested days"):
        ForecastAssessmentService().assess(
            {"LAHORE": {**_forecast(), "daily": {
                key: values[:1] for key, values in _forecast()["daily"].items()
            }}},
            [],
            expected_days=3,
        )
