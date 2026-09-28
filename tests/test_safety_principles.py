import json
from datetime import UTC, datetime
from unittest.mock import MagicMock, patch

from app import create_app
from domain.hazard import Certainty, HazardType, Severity, Urgency
from domain.warning import WarningStatus, WarningVersion
from repositories.memory import InMemoryRepository
from services.forecast_assessment_service import ForecastAssessmentService
from services.warning_language_service import (
    WarningLanguage,
    WarningLanguageService,
    _build_forecast_summary,
    _fmt_datetime,
)


def _warning() -> WarningVersion:
    return WarningVersion(
        event_id="warning-1",
        version=3,
        status=WarningStatus.APPROVED,
        finding_id="finding-1",
        finding_fingerprint="fingerprint-1",
        hazard_type=HazardType.HEAVY_RAIN,
        severity=Severity.SEVERE,
        certainty=Certainty.HIGH,
        urgency=Urgency.IMMEDIATE,
        location_id="PK:PUNJAB:LAHORE",
        onset=datetime(2026, 9, 21, 6, tzinfo=UTC),
        expiry=datetime(2026, 9, 22, 6, tzinfo=UTC),
        source_run_ids=("run-1",),
        rule_version="rain-1.0.0",
        evidence=(),
        dedupe_fingerprint="fingerprint-1",
        created_at=datetime(2026, 9, 21, 5, tzinfo=UTC),
        created_by="hazard-workflow",
    )


def _llm_payload(
    warning: WarningVersion,
    english: str = "Severe heavy rain is expected for Lahore.",
    urdu: str = "لاہور کے لیے تیز بارش کا شدید انتباہ۔",
    forecast: dict | None = None,
    **overrides,
) -> str:
    payload = {
        "location_id": warning.location_id,
        "hazard_type": warning.hazard_type.value,
        "severity": warning.severity.value,
        "certainty": warning.certainty.value,
        "urgency": warning.urgency.value,
        "onset": warning.onset.isoformat(),
        "expiry": warning.expiry.isoformat(),
        "forecast_facts": WarningLanguageService._canonical_forecast_facts(forecast),
        "english": english,
        "urdu": urdu,
    }
    payload.update(overrides)
    return json.dumps(payload, ensure_ascii=False)


def _client(weather_service, repository=None):
    repository = repository or InMemoryRepository()
    workflow = MagicMock()
    workflow.events_for_runs.return_value = []
    app = create_app(
        {"TESTING": True},
        services={
            "weather": weather_service,
            "hazard_workflow": workflow,
            "forecast_assessment": ForecastAssessmentService(),
        },
        repository=repository,
    )
    return app.test_client(), workflow


# ── Deterministic rendering tests (LLM disabled) ───────────────────────────


def test_deterministic_renderer_preserves_all_canonical_safety_fields():
    warning = _warning()

    service = WarningLanguageService(use_llm=False)
    language = service.render(warning)

    for value in (
        warning.hazard_type.value.replace("_", " ").title(),
        warning.severity.value,
        warning.certainty.value,
        warning.urgency.value,
        _fmt_datetime(warning.onset),
        _fmt_datetime(warning.expiry),
    ):
        assert value.lower() in language.english.lower()
    assert language.urdu
    assert language.renderer == "deterministic-template-v1"


def test_deterministic_renderer_handles_all_hazard_types():
    service = WarningLanguageService(use_llm=False)

    for hazard in HazardType:
        warning = WarningVersion(
            event_id="w-1",
            version=1,
            status=WarningStatus.APPROVED,
            finding_id="f-1",
            finding_fingerprint="fp-1",
            hazard_type=hazard,
            severity=Severity.WARNING,
            certainty=Certainty.MODERATE,
            urgency=Urgency.EARLY,
            location_id="PK-PB-LHE",
            onset=datetime(2026, 9, 21, 6, tzinfo=UTC),
            expiry=datetime(2026, 9, 22, 6, tzinfo=UTC),
            source_run_ids=("run-1",),
            rule_version="v1",
            evidence=(),
            dedupe_fingerprint="fp-1",
            created_at=datetime(2026, 9, 21, 5, tzinfo=UTC),
            created_by="system",
        )
        lang = service.render(warning)
        assert lang.english  # not empty
        assert lang.urdu  # not empty
        assert lang.renderer == "deterministic-template-v1"


def test_forecast_summary_covers_complete_selected_range():
    forecast = {
        "daily": {
            "time": ["2026-09-25", "2026-09-26"],
            "temperature_2m_max": [31, 29],
            "temperature_2m_min": [20, 19],
            "precipitation_sum": [0, 8],
            "precipitation_probability_max": [10, 70],
            "windspeed_10m_max": [25, 35],
            "windgusts_10m_max": [45, 55],
            "weathercode": [1, 61],
            "snowfall_sum": [0, 0],
            "uv_index_max": [7, 5],
        }
    }

    summary = _build_forecast_summary(forecast)

    assert "2026-09-25" in summary
    assert "2026-09-26" in summary
    assert "high 31°C" in summary
    assert "rain 8 mm" in summary
    assert "gusts 55 km/h" in summary


# ── LLM-enhanced rendering tests ───────────────────────────────────────────


def test_llm_renderer_returns_llm_enhanced_on_success():
    warning = _warning()

    mock_response = MagicMock()
    mock_response.content = _llm_payload(
        warning,
        english=(
            "Severe heavy rain is expected for Lahore. Residents should avoid "
            "flood-prone areas and stay informed."
        ),
        urdu="لاہور کے لیے تیز بارش کا شدید انتباہ۔ نشیبی علاقوں سے دور رہیں۔",
    )

    with patch("services.warning_language_service.ChatOpenAI") as mock_llm:
        mock_llm.return_value.invoke.return_value = mock_response
        service = WarningLanguageService(use_llm=True)
        language = service.render(warning)

    assert language.renderer == "llm-grounded-v2"
    assert language.schema_version == "warning-language-v2"
    assert language.model == "qwen/qwen3.8-27b"
    assert language.prompt_hash
    assert "Severe" in language.english or "heavy rain" in language.english.lower()


def test_llm_renderer_falls_back_on_llm_failure():
    warning = _warning()

    with patch("services.warning_language_service.ChatOpenAI") as mock_llm:
        mock_llm.return_value.invoke.side_effect = ConnectionError("LLM down")
        service = WarningLanguageService(use_llm=True)
        with patch.object(service, "_call_llm_http", return_value=""):
            language = service.render(warning)

    # Should fall back to deterministic
    assert language.renderer == "deterministic-template-v1"
    assert "Heavy rain" in language.english
    assert "تیز بارش" in language.urdu


def test_required_llm_renderer_raises_instead_of_returning_template():
    warning = _warning()

    with patch("services.warning_language_service.ChatOpenAI") as mock_llm:
        mock_llm.return_value.invoke.side_effect = ConnectionError("Model unloaded")
        service = WarningLanguageService(use_llm=True)

        import pytest

        with patch.object(service, "_call_llm_http", return_value=""):
            with pytest.raises(RuntimeError, match="could not generate"):
                service.render(warning, require_llm=True)


def test_llm_renderer_recovers_when_langchain_reports_model_unloaded():
    warning = _warning()
    recovered = _llm_payload(
        warning,
        english="Detailed selected-range forecast. Severe heavy rain is expected.",
        urdu="تفصیلی موسمی پیش گوئی۔ تیز بارش کا شدید انتباہ۔",
    )

    with patch("services.warning_language_service.ChatOpenAI") as mock_llm:
        mock_llm.return_value.invoke.side_effect = RuntimeError("Model unloaded")
        service = WarningLanguageService(use_llm=True)
        with patch.object(service, "_call_llm_http", return_value=recovered):
            language = service.render(warning, require_llm=True)

    assert language.renderer == "llm-grounded-v2"
    assert "selected-range forecast" in language.english


def test_llm_renderer_falls_back_on_bad_json():
    warning = _warning()

    mock_response = MagicMock()
    mock_response.content = "Sorry, I can't help with that."

    with patch("services.warning_language_service.ChatOpenAI") as mock_llm:
        mock_llm.return_value.invoke.return_value = mock_response
        service = WarningLanguageService(use_llm=True)
        language = service.render(warning)

    assert language.renderer == "deterministic-template-v1"


def test_llm_renderer_falls_back_on_missing_keys():
    warning = _warning()

    mock_response = MagicMock()
    mock_response.content = '{"english": "Advisory text"}'

    with patch("services.warning_language_service.ChatOpenAI") as mock_llm:
        mock_llm.return_value.invoke.return_value = mock_response
        service = WarningLanguageService(use_llm=True)
        language = service.render(warning)

    assert language.renderer == "deterministic-template-v1"


def test_llm_renderer_rejects_extra_fields():
    warning = _warning()
    mock_response = MagicMock()
    mock_response.content = _llm_payload(warning, recommendation="Evacuate")

    with patch("services.warning_language_service.ChatOpenAI") as mock_llm:
        mock_llm.return_value.invoke.return_value = mock_response
        language = WarningLanguageService(use_llm=True).render(warning)

    assert language.renderer == "deterministic-template-v1"


def test_llm_renderer_rejects_canonical_fact_drift():
    warning = _warning()
    mock_response = MagicMock()
    mock_response.content = _llm_payload(warning, severity="extreme")

    with patch("services.warning_language_service.ChatOpenAI") as mock_llm:
        mock_llm.return_value.invoke.return_value = mock_response
        language = WarningLanguageService(use_llm=True).render(warning)

    assert language.renderer == "deterministic-template-v1"


def test_llm_renderer_rejects_invented_numbers():
    warning = _warning()
    mock_response = MagicMock()
    mock_response.content = _llm_payload(
        warning,
        english="Severe heavy rain with 999 mm is expected for Lahore.",
    )

    with patch("services.warning_language_service.ChatOpenAI") as mock_llm:
        mock_llm.return_value.invoke.return_value = mock_response
        language = WarningLanguageService(use_llm=True).render(warning)

    assert language.renderer == "deterministic-template-v1"


def test_llm_renderer_rejects_altered_structured_forecast_fact():
    warning = _warning()
    forecast = {
        "daily": {
            "time": ["2026-09-21"],
            "temperature_2m_max": [35],
        }
    }
    facts = WarningLanguageService._canonical_forecast_facts(forecast)
    facts[0]["temperature_2m_max"] = 99
    mock_response = MagicMock()
    mock_response.content = _llm_payload(
        warning,
        forecast=forecast,
        forecast_facts=facts,
    )

    with patch("services.warning_language_service.ChatOpenAI") as mock_llm:
        mock_llm.return_value.invoke.return_value = mock_response
        language = WarningLanguageService(use_llm=True).render(
            warning, forecast=forecast
        )

    assert language.renderer == "deterministic-template-v1"


def test_llm_renderer_rejects_urdu_without_canonical_hazard_and_severity():
    warning = _warning()
    mock_response = MagicMock()
    mock_response.content = _llm_payload(
        warning,
        urdu="لاہور کے لیے موسم کی اطلاع۔",
    )

    with patch("services.warning_language_service.ChatOpenAI") as mock_llm:
        mock_llm.return_value.invoke.return_value = mock_response
        language = WarningLanguageService(use_llm=True).render(warning)

    assert language.renderer == "deterministic-template-v1"


def test_llm_renderer_handles_markdown_fenced_json():
    warning = _warning()

    mock_response = MagicMock()
    mock_response.content = f"```json\n{_llm_payload(warning)}\n```"

    with patch("services.warning_language_service.ChatOpenAI") as mock_llm:
        mock_llm.return_value.invoke.return_value = mock_response
        service = WarningLanguageService(use_llm=True)
        language = service.render(warning)

    assert language.renderer == "llm-grounded-v2"
    assert "rain" in language.english.lower()


# ── Integration: route with LLM disabled (deterministic) ───────────────────


def test_candidates_are_rendered_as_bilingual_alert_text():
    warning = _warning()
    finding = MagicMock()
    finding.fingerprint = "fingerprint-1"
    finding.location.location_id = "PK-PB-LHE"
    finding.hazard_type = HazardType.HEAVY_RAIN
    finding.severity = Severity.SEVERE
    finding.certainty = Certainty.HIGH
    finding.urgency = Urgency.IMMEDIATE

    from domain.warning import WarningEvent, WarningStatus

    event = WarningEvent(
        event_id="warning-1",
        dedupe_fingerprint="fingerprint-1",
        active_version=3,
        current_status=WarningStatus.APPROVED,
        created_at=warning.created_at,
        updated_at=warning.created_at,
    )

    weather = MagicMock()
    weather.get_bulk_weather_data.return_value = {
        "LAHORE": {
            "daily": {
                "time": ["2026-09-21"],
                "temperature_2m_max": [32],
                "temperature_2m_min": [22],
                "precipitation_sum": [25],
                "precipitation_probability_max": [90],
                "windspeed_10m_max": [30],
                "windgusts_10m_max": [50],
                "weathercode": [65],
                "snowfall_sum": [0],
                "uv_index_max": [4],
            },
            "_meta": {"run_id": "run-1"},
        }
    }
    workflow = MagicMock()
    workflow.events_for_runs.return_value = [event]
    workflow.repository.get_warning_version.return_value = warning

    with patch("routes.api_routes._warning_renderer") as mock_renderer:
        mock_renderer.render.return_value = WarningLanguage(
            english="Heavy rain — Severe for Lahore. Certainty is High.",
            urdu="لاہور کے لیے تیز بارش — شدید۔ یقین زیادہ ہے۔",
            renderer="deterministic-template-v1",
        )
        client = create_app(
            {"TESTING": True},
            services={
                "weather": weather,
                "hazard_workflow": workflow,
                "forecast_assessment": ForecastAssessmentService(),
            },
            repository=InMemoryRepository(),
        ).test_client()

        response = client.post(
            "/generate_forecast_and_alerts",
            json={"province": "PUNJAB", "districts": ["LAHORE"], "forecast_days": 1},
        )

        mock_renderer.render.assert_called_once_with(
            warning,
            forecast=weather.get_bulk_weather_data.return_value["LAHORE"],
        )

    assert response.status_code == 200
    assert response.json["status"] == "success"
    assert response.json["candidate_count"] == 1
    alert_text = response.json["alert_text"]
    district_key = [k for k in alert_text][0]
    assert "english" in alert_text[district_key]
    assert "urdu" in alert_text[district_key]
    assert alert_text[district_key]["schema_version"] == "warning-language-v2"
    assert alert_text[district_key]["validator_version"] == "warning-grounding-v1"
    assert "Heavy rain" in alert_text[district_key]["english"]
    assert "تیز بارش" in alert_text[district_key]["urdu"]


# ── Existing fail-closed tests (unchanged) ─────────────────────────────────


def test_incomplete_forecast_fails_closed_and_preserves_current_alert():
    repository = InMemoryRepository()
    repository.save_alert("PUNJAB", "LAHORE", 1, "current approved warning")
    weather = MagicMock()
    weather.get_bulk_weather_data.return_value = {}
    client, workflow = _client(weather, repository)

    response = client.post(
        "/generate_forecast_and_alerts",
        json={"province": "PUNJAB", "districts": ["LAHORE"], "forecast_days": 1},
    )

    assert response.status_code == 206
    assert response.json["status"] == "insufficient_data"
    assert "all-clear" in response.json["message"]
    assert repository.get_alert("PUNJAB", "LAHORE", 1) == "current approved warning"
    workflow.events_for_runs.assert_not_called()


def test_provider_failure_is_unavailable_and_preserves_current_alert():
    repository = InMemoryRepository()
    repository.save_alert("PUNJAB", "LAHORE", 1, "current approved warning")
    weather = MagicMock()
    weather.get_bulk_weather_data.side_effect = TimeoutError("provider timeout")
    client, workflow = _client(weather, repository)

    response = client.post(
        "/generate_alerts",
        json={"province": "PUNJAB", "districts": ["LAHORE"], "forecast_days": 1},
    )

    assert response.status_code == 503
    assert response.json["status"] == "unavailable"
    assert repository.get_alert("PUNJAB", "LAHORE", 1) == "current approved warning"
    workflow.events_for_runs.assert_not_called()


def test_complete_forecast_without_findings_reports_no_imminent_threat():
    weather = MagicMock()
    weather.get_bulk_weather_data.return_value = {
        "LAHORE": {
            "daily": {
                "time": ["2026-09-21"],
                "temperature_2m_max": [30],
                "temperature_2m_min": [20],
                "precipitation_sum": [0],
                "precipitation_probability_max": [5],
                "windspeed_10m_max": [15],
                "windgusts_10m_max": [20],
                "weathercode": [1],
                "snowfall_sum": [0],
                "uv_index_max": [6],
            },
            "_meta": {"run_id": "run-1"},
        }
    }
    client, workflow = _client(weather)

    response = client.post(
        "/generate_alerts",
        json={"province": "PUNJAB", "districts": ["LAHORE"], "forecast_days": 1},
    )

    assert response.status_code == 200
    assert response.json["status"] == "no_imminent_threat_identified"
    assert "No imminent weather-related threat was identified" in (
        response.json["message"]
    )
    assert response.json["assessment"]["districts"][0]["forecast_summary"]
    workflow.events_for_runs.assert_called_once_with({"run-1"})


def test_incomplete_daily_data_cannot_report_no_imminent_threat():
    weather = MagicMock()
    weather.get_bulk_weather_data.return_value = {
        "LAHORE": {"daily": {}, "_meta": {"run_id": "run-1"}}
    }
    client, workflow = _client(weather)

    response = client.post(
        "/generate_alerts",
        json={"province": "PUNJAB", "districts": ["LAHORE"], "forecast_days": 1},
    )

    assert response.status_code == 206
    assert response.json["status"] == "insufficient_data"
    assert "cannot be issued" in response.json["message"]
    workflow.events_for_runs.assert_called_once_with({"run-1"})


def test_missing_run_provenance_cannot_report_no_imminent_threat():
    forecast = {
        "daily": {
            "time": ["2026-09-21"],
            "temperature_2m_max": [30],
            "temperature_2m_min": [20],
            "precipitation_sum": [0],
            "precipitation_probability_max": [5],
            "windspeed_10m_max": [15],
            "windgusts_10m_max": [20],
            "weathercode": [1],
            "snowfall_sum": [0],
            "uv_index_max": [6],
        }
    }
    weather = MagicMock()
    weather.get_bulk_weather_data.return_value = {"LAHORE": forecast}
    client, workflow = _client(weather)

    response = client.post(
        "/generate_alerts",
        json={"province": "PUNJAB", "districts": ["LAHORE"], "forecast_days": 1},
    )

    assert response.status_code == 206
    assert response.json["status"] == "insufficient_data"
    assert "provenance is incomplete" in response.json["message"]
    workflow.events_for_runs.assert_not_called()


def test_missing_active_warning_version_fails_closed():
    weather = MagicMock()
    weather.get_bulk_weather_data.return_value = {
        "LAHORE": {
            "daily": {
                "time": ["2026-09-21"],
                "temperature_2m_max": [30],
                "temperature_2m_min": [20],
                "precipitation_sum": [0],
                "precipitation_probability_max": [5],
                "windspeed_10m_max": [15],
                "windgusts_10m_max": [20],
                "weathercode": [1],
                "snowfall_sum": [0],
                "uv_index_max": [6],
            },
            "_meta": {"run_id": "run-1"},
        }
    }
    client, workflow = _client(weather)
    event = MagicMock(event_id="warning-1", active_version=1)
    workflow.events_for_runs.return_value = [event]
    workflow.repository.get_warning_version.return_value = None

    response = client.post(
        "/generate_alerts",
        json={"province": "PUNJAB", "districts": ["LAHORE"], "forecast_days": 1},
    )

    assert response.status_code == 503
    assert response.json["status"] == "unavailable"
    assert "cannot be issued" in response.json["message"]
