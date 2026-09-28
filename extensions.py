import logging

from flask import Flask, current_app

from repositories.mongo import MongoRepository
from repositories.postgres import PostgresRepository
from services.alert_service import AlertService
from services.forecast_assessment_service import ForecastAssessmentService
from services.hazard_workflow_service import HazardWorkflowService
from services.map_service import MapService
from services.weather_service import WeatherService
from utils.health_check import get_health_status

logger = logging.getLogger(__name__)


def init_repository(app: Flask, repository=None) -> None:
    """Register the persistence adapter for this application."""
    if repository is None:
        backend = app.config.get("REPOSITORY_BACKEND", "mongodb")
        if backend == "postgres":
            repository = PostgresRepository(
                database_url=app.config["DATABASE_URL"],
                cache_time=app.config["CACHE_TIME"],
                connect_timeout=app.config["DATABASE_CONNECT_TIMEOUT"],
            )
        elif backend == "mongodb":
            repository = MongoRepository(
                uri=app.config["MONGODB_URI"],
                database_name=app.config["MONGODB_DATABASE"],
                cache_time=app.config["CACHE_TIME"],
                timeout_ms=app.config["MONGODB_TIMEOUT_MS"],
            )
        else:
            raise ValueError(f"Unsupported repository backend: {backend}")
        repository.initialize()
    app.extensions["repository"] = repository


def init_services(
    app: Flask,
    services: dict | None = None,
    config: dict | None = None,
) -> None:
    """Register application services, preserving explicitly injected adapters."""
    configured_services = dict(services or {})
    service_config = config or app.config
    repository = app.extensions["repository"]
    if "hazard_workflow" not in configured_services:
        configured_services["hazard_workflow"] = HazardWorkflowService(repository)
    configured_services.setdefault("forecast_assessment", ForecastAssessmentService())
    if "weather" not in configured_services:
        configured_services["weather"] = WeatherService(
            service_config,
            repository,
            on_forecast_saved=configured_services["hazard_workflow"].process_forecast,
        )
    if "alert" not in configured_services:
        configured_services["alert"] = AlertService(service_config, repository)
    if "map" not in configured_services:
        configured_services["map"] = MapService(repository)
    configured_services.setdefault("health", get_health_status)
    app.extensions["services"] = configured_services


def get_service(name: str):
    """Return a service registered for the current Flask application."""
    return current_app.extensions["services"][name]
