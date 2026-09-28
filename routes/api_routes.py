import json
import logging

from flask import Blueprint, jsonify, request

from domain.warning import ActorRole, InvalidWarningTransitionError, WarningStatus
from extensions import get_service
from models import PROVINCES
from services import database
from services.warning_language_service import WarningLanguageService, _parse_district
from utils.formatting import create_weather_dataframe
from utils.validation import (
    validate_api_request_data,
    validate_district,
    validate_forecast_days,
    validate_province,
)

_warning_renderer = WarningLanguageService()

# Initialize Blueprint
api_bp = Blueprint("api", __name__)
logger = logging.getLogger(__name__)


def _operator_identity():
    """Read temporary explicit actor headers until authentication is introduced."""
    actor_id = request.headers.get("X-Actor-Id", "").strip()
    role_value = request.headers.get("X-Actor-Role", "").strip().lower()
    if not actor_id or not role_value:
        raise ValueError("X-Actor-Id and X-Actor-Role headers are required")
    try:
        role = ActorRole(role_value)
    except ValueError as exc:
        raise ValueError("X-Actor-Role is invalid") from exc
    return actor_id, role


def _warning_error(error):
    if isinstance(error, KeyError):
        return jsonify({"status": "not_found", "message": str(error)}), 404
    if isinstance(error, InvalidWarningTransitionError):
        return jsonify({"status": "rejected", "message": str(error)}), 409
    if isinstance(error, ValueError):
        return jsonify({"status": "error", "message": str(error)}), 400
    logger.exception("Warning operation failed")
    return jsonify(
        {"status": "unavailable", "message": "Warning operation is unavailable"}
    ), 503


@api_bp.route("/warnings", methods=["GET"])
def list_warnings():
    """List current warning events for the operator review queue."""
    status_value = request.args.get("status")
    try:
        _operator_identity()
        status = WarningStatus(status_value) if status_value else None
        events = get_service("hazard_workflow").list_events(status)
        return jsonify(
            {
                "status": "success",
                "warnings": [event.to_document() for event in events],
            }
        )
    except ValueError as exc:
        return jsonify({"status": "error", "message": str(exc)}), 400


@api_bp.route("/warnings/<event_id>", methods=["GET"])
def get_warning(event_id):
    """Return canonical evidence and immutable audit history for review."""
    try:
        _operator_identity()
        detail = get_service("hazard_workflow").get_event_detail(event_id)
        return jsonify({"status": "success", **detail})
    except Exception as exc:
        return _warning_error(exc)


@api_bp.route("/warnings/<event_id>/transitions", methods=["POST"])
def transition_warning(event_id):
    """Advance a warning using the domain role and separation policy."""
    data = request.get_json(silent=True) or {}
    try:
        actor_id, role = _operator_identity()
        target = WarningStatus(data.get("target", ""))
        if target == WarningStatus.PUBLISHED:
            raise InvalidWarningTransitionError(
                "published status requires the sandbox publication endpoint"
            )
        version = get_service("hazard_workflow").transition(
            event_id, target, actor_id, role, data.get("reason", "")
        )
        return jsonify({"status": "success", "version": version.to_document()})
    except Exception as exc:
        return _warning_error(exc)


@api_bp.route("/warnings/<event_id>/publish-sandbox", methods=["POST"])
def publish_warning_sandbox(event_id):
    """Publish an approved warning to the operations-dashboard sandbox only."""
    data = request.get_json(silent=True) or {}
    try:
        actor_id, role = _operator_identity()
        if role not in {ActorRole.PUBLISHER, ActorRole.ADMIN}:
            raise InvalidWarningTransitionError(
                "publisher or admin role is required for sandbox publication"
            )
        version, publication, created = get_service(
            "hazard_workflow"
        ).publish_to_sandbox(
            event_id, actor_id, role, data.get("reason", "")
        )
        return jsonify(
            {
                "status": "success",
                "created": created,
                "version": version.to_document(),
                "publication": publication.to_document(),
            }
        )
    except Exception as exc:
        return _warning_error(exc)


@api_bp.route("/get_forecast/<province>/<district>/<int:days>")
def get_forecast(province, district, days):
    """
    Get weather forecast for a specific district.

    Args:
        province: Province name
        district: District name
        days: Number of forecast days

    Returns:
        JSON response with forecast data or error
    """
    # Validate parameters
    if not validate_province(province):
        logger.warning(f"Invalid province in forecast request: {province}")
        return jsonify({"error": "Invalid province"}), 400

    if not validate_district(district):
        logger.warning(f"Invalid district in forecast request: {district}")
        return jsonify({"error": "Invalid district"}), 400

    if not validate_forecast_days(days):
        logger.warning(f"Invalid forecast days in request: {days}")
        return jsonify({"error": "Invalid forecast days"}), 400

    data = get_service("weather").get_weather_forecast(province, district, days)
    if not data:
        return jsonify(
            {
                "district": district,
                "forecast": [],
                "error": "No forecast data available",
            }
        )

    # Convert to DataFrame format for display with caching
    daily = data["daily"]
    cache_key = f"forecast_{province}_{district}_{days}"
    df = create_weather_dataframe(daily, cache_key)

    return jsonify(
        {
            "district": district,
            "forecast": df.to_dict("records") if not df.empty else [],
            "days": days,
            "meta": data.get("_meta", {}),
        }
    )


@api_bp.route("/get_alert/<province>/<district>/<int:days>")
def get_alert(province, district, days):
    # Validate parameters
    if not validate_province(province):
        logger.warning(f"Invalid province in alert request: {province}")
        return jsonify({"error": "Invalid province"}), 400

    if not validate_district(district):
        logger.warning(f"Invalid district in alert request: {district}")
        return jsonify({"error": "Invalid district"}), 400

    if not validate_forecast_days(days):
        logger.warning(f"Invalid forecast days in alert request: {days}")
        return jsonify({"error": "Invalid forecast days"}), 400

    data = get_service("alert").get_alert(province, district, days)
    if not data:
        return jsonify(
            {
                "district": district,
                "status": "no_data",
                "alert": "No alert generated yet.",
            }
        )

    data["status"] = "success"
    return jsonify(data)


@api_bp.route("/get_all_alerts/<int:days>")
def get_all_alerts(days):
    """Return all stored alerts for all provinces and districts."""
    # Validate forecast days
    if not validate_forecast_days(days):
        logger.warning(f"Invalid forecast days in get all alerts request: {days}")
        return jsonify({"error": "Invalid forecast days"}), 400

    # Initialize all provinces with empty alerts
    all_alerts = {}
    for province in PROVINCES.keys():
        all_alerts[province] = {}
        for district in PROVINCES[province].keys():
            all_alerts[province][district] = "⚠️ No alert generated yet."

    # Fetch alerts from the configured repository.
    db_alerts = database.get_all_alerts(days)

    # Merge DB alerts into the response structure and parse JSON
    for province, districts_data in db_alerts.items():
        if province in all_alerts:
            for district, alert_text in districts_data.items():
                if district in all_alerts[province]:
                    # Try to parse JSON if it looks like one
                    try:
                        if alert_text and (
                            alert_text.strip().startswith("{")
                            or alert_text.strip().startswith("[")
                        ):
                            parsed_alert = json.loads(alert_text)
                            all_alerts[province][district] = parsed_alert
                        else:
                            # Legacy text compatibility
                            all_alerts[province][district] = {
                                "english": alert_text,
                                "urdu": "",
                            }
                    except (json.JSONDecodeError, TypeError):
                        # Fallback for plain text
                        all_alerts[province][district] = {
                            "english": alert_text,
                            "urdu": "",
                        }

    return jsonify(all_alerts)


@api_bp.route("/generate_forecast", methods=["POST"])
def generate_forecast():
    """
    Generate weather forecasts for selected districts.

    Expects JSON payload with province, districts, and forecast_days.

    Returns:
        JSON response with success/error status
    """
    try:
        data = request.get_json()
        if not data:
            return (
                jsonify({"status": "error", "message": "Invalid JSON data"}),
                400,
            )

        # Validate input data
        is_valid, error_msg = validate_api_request_data(data)
        if not is_valid:
            logger.warning(f"Invalid forecast request: {error_msg}")
            return jsonify({"status": "error", "message": error_msg}), 400

        province = data.get("province", "Punjab")
        districts = data.get("districts", [])
        forecast_days = data.get("forecast_days", 1)

    except Exception as e:
        logger.error(f"Error parsing forecast request: {e}")
        return (
            jsonify({"status": "error", "message": "Invalid request format"}),
            400,
        )

    # Get selected districts or all districts in province
    if not districts:
        districts_to_fetch = PROVINCES[province]
    else:
        districts_to_fetch = {
            d: PROVINCES[province][d] for d in districts if d in PROVINCES[province]
        }

    weather_data = get_service("weather").get_bulk_weather_data(
        province, districts_to_fetch, forecast_days
    )

    statuses = {
        payload.get("_meta", {}).get("status", "unknown")
        for payload in weather_data.values()
    }
    response_status = (
        "success"
        if len(weather_data) == len(districts_to_fetch)
        else "partial"
        if weather_data
        else "unavailable"
    )
    status_code = 200 if response_status == "success" else 206 if weather_data else 503
    return jsonify(
        {
            "status": response_status,
            "message": f"Forecast generated for {len(weather_data)} districts",
            "province": province,
            "forecast_days": forecast_days,
            "requested_districts": len(districts_to_fetch),
            "available_districts": len(weather_data),
            "data_statuses": sorted(statuses),
        }
    ), status_code


@api_bp.route("/generate_alerts", methods=["POST"])
def generate_alerts():
    return _run_deterministic_analysis(request.get_json(silent=True))


@api_bp.route("/generate_forecast_and_alerts", methods=["POST"])
def generate_forecast_and_alerts():
    return _run_deterministic_analysis(request.get_json(silent=True))


def _run_deterministic_analysis(data):
    """Ingest forecasts and report rule-engine candidates without LLM decisions."""
    if not data:
        return jsonify({"status": "error", "message": "Invalid JSON data"}), 400
    is_valid, error_msg = validate_api_request_data(data)
    if not is_valid:
        return jsonify({"status": "error", "message": error_msg}), 400

    province = data.get("province", "PUNJAB")
    districts = data.get("districts", [])
    forecast_days = data.get("forecast_days", 1)
    district_source = PROVINCES[province]
    districts_to_fetch = (
        district_source
        if not districts
        else {district: district_source[district] for district in districts}
    )

    try:
        weather_data = get_service("weather").get_bulk_weather_data(
            province, districts_to_fetch, forecast_days
        )
    except Exception:
        logger.exception("Deterministic analysis failed during forecast ingestion")
        return jsonify(
            {
                "status": "unavailable",
                "message": (
                    "Forecast analysis is unavailable; existing warnings are "
                    "unchanged."
                ),
                "requested_districts": len(districts_to_fetch),
                "available_districts": 0,
                "candidate_count": 0,
            }
        ), 503

    available = len(weather_data)
    if available != len(districts_to_fetch):
        return jsonify(
            {
                "status": "insufficient_data",
                "message": "Forecast coverage is incomplete; no all-clear was issued.",
                "requested_districts": len(districts_to_fetch),
                "available_districts": available,
                "candidate_count": 0,
            }
        ), 206

    run_ids = {
        payload.get("_meta", {}).get("run_id")
        for payload in weather_data.values()
        if payload.get("_meta", {}).get("run_id")
    }
    if len(run_ids) != len(weather_data):
        return jsonify(
            {
                "status": "insufficient_data",
                "message": (
                    "Forecast provenance is incomplete; an imminent-threat "
                    "statement cannot be issued."
                ),
                "requested_districts": len(districts_to_fetch),
                "available_districts": available,
                "candidate_count": 0,
            }
        ), 206
    hazard_workflow = get_service("hazard_workflow")
    events = hazard_workflow.events_for_runs(run_ids)

    try:
        alert_text, warning_versions = _render_warning_versions(
            events, hazard_workflow, weather_data
        )
    except RuntimeError as exc:
        logger.error("Warning assessment failed closed: %s", exc)
        return jsonify(
            {
                "status": "unavailable",
                "message": (
                    "Stored warning state is incomplete; an imminent-threat "
                    "statement cannot be issued."
                ),
                "requested_districts": len(districts_to_fetch),
                "available_districts": available,
                "candidate_count": len(events),
            }
        ), 503

    try:
        assessment = get_service("forecast_assessment").assess(
            weather_data, warning_versions, forecast_days
        )
    except ValueError as exc:
        logger.warning("Forecast assessment rejected incomplete data: %s", exc)
        return jsonify(
            {
                "status": "insufficient_data",
                "message": (
                    "Forecast detail is incomplete; an imminent-threat statement "
                    "cannot be issued."
                ),
                "requested_districts": len(districts_to_fetch),
                "available_districts": available,
                "candidate_count": len(events),
            }
        ), 206

    if warning_versions:
        status = "success"
        message = (
            f"Created {len(events)} deterministic warning candidate(s). "
            "Review required before publication."
        )
    else:
        status = "no_imminent_threat_identified"
        message = assessment.threat_statement

    return jsonify(
        {
            "status": status,
            "message": message,
            "alert_text": alert_text,
            "assessment": assessment.to_dict(),
            "province": province,
            "forecast_days": forecast_days,
            "requested_districts": len(districts_to_fetch),
            "available_districts": available,
            "candidate_count": len(events),
            "event_ids": [event.event_id for event in events],
        }
    )


def _render_warning_versions(events, hazard_workflow, weather_data):
    """Load canonical versions and render bilingual candidate text."""
    alert_text: dict[str, dict[str, str]] = {}
    warning_versions = []
    for event in events:
        version = hazard_workflow.repository.get_warning_version(
            event.event_id, event.active_version
        )
        if version is None:
            raise RuntimeError(
                f"active warning version is missing for event {event.event_id}"
            )
        warning_versions.append(version)
        district_key = _parse_district(version.location_id)
        forecast = weather_data.get(district_key) or weather_data.get(
            district_key.upper()
        )
        if forecast is None:
            raise RuntimeError(
                f"warning location does not match requested forecasts: "
                f"{version.location_id}"
            )
        try:
            rendered = _warning_renderer.render(version, forecast=forecast)
        except Exception as exc:
            raise RuntimeError(
                f"bilingual rendering failed for event {event.event_id}"
            ) from exc
        alert_text[district_key] = {
            "english": rendered.english,
            "urdu": rendered.urdu,
            "renderer": rendered.renderer,
            "schema_version": rendered.schema_version,
            "prompt_version": rendered.prompt_version,
            "glossary_version": rendered.glossary_version,
            "validator_version": rendered.validator_version,
            "model": rendered.model,
            "prompt_hash": rendered.prompt_hash,
        }
    return alert_text, warning_versions


@api_bp.route("/purge_cache", methods=["POST"])
def purge_cache():
    """Purge cache for selected districts"""
    try:
        data = request.get_json()
        if not data:
            return jsonify({"status": "error", "message": "Invalid JSON data"}), 400

        province = data.get("province")
        districts = data.get("districts", [])
        forecast_days = data.get("forecast_days", 1)

        if not validate_province(province):
            return jsonify({"status": "error", "message": "Invalid province"}), 400

        # If no districts provided, purge all for the province
        if not districts:
            districts = list(PROVINCES.get(province, {}).keys())

        # Database purge handles both alerts and weather cache
        purged_count = database.purge_cache_db(province, districts, forecast_days)

        return jsonify(
            {
                "status": "success",
                "message": (
                    "Cache purged successfully. "
                    f"Deleted approx {purged_count} records."
                ),
                "purged_count": purged_count,
            }
        )

    except Exception as e:
        logger.error(f"Error purging cache: {e}")
        return jsonify({"status": "error", "message": "Failed to purge cache"}), 500


@api_bp.route("/health")
def health_check():
    """Health check endpoint for monitoring"""
    health_status = get_service("health")()
    status_code = 200 if health_status["status"] == "healthy" else 503
    return jsonify(health_status), status_code


@api_bp.route("/usage")
def api_usage():
    """Return daily API usage counters for tracked providers."""
    from services.api_usage import get_all_usage

    usage = get_all_usage()
    return jsonify({"status": "success", "usage": usage})
