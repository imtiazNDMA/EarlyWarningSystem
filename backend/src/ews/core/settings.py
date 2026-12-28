"""Typed application settings, read from EWS_* environment variables."""

from functools import lru_cache
from pathlib import Path
from typing import Literal, Self

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application configuration.

    Every field has a default suited to local development, so importing the
    application never fails because a variable is unset.
    """

    model_config = SettingsConfigDict(
        env_prefix="EWS_", env_file=".env", extra="ignore"
    )

    environment: Literal["development", "test", "production"] = "development"
    # Origins other than the site itself that may call the API from a browser.
    # Empty means same-origin only, which is what the nginx and Vite proxies need.
    cors_allowed_origins: list[str] = []
    # Request bodies larger than this are refused before they are read
    max_request_bytes: int = Field(default=65_536, ge=1)
    database_url: str = "postgresql+asyncpg://ews:ews@localhost:5434/ews"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    # Port each process serves /metrics on; 0 turns it off. Keep it unpublished
    metrics_port: int = Field(default=0, ge=0, le=65535)
    # Where the backend queries Prometheus for the traffic report; unset turns it off
    prometheus_url: str | None = None
    health_check_timeout_seconds: float = 3.0
    # Required in the X-Admin-Token header to trigger work; admin actions
    # are disabled while this is unset
    admin_token: str | None = None
    # A signed-in session unused for this long must sign in again
    session_idle_minutes: int = Field(default=60, ge=1)
    # Send the session cookie over HTTPS only. Browsers treat localhost as
    # secure, so only plain-HTTP hosts other than localhost need this off
    session_cookie_secure: bool = True

    # Forecast source
    open_meteo_forecast_url: str = "https://api.open-meteo.com/v1/forecast"
    open_meteo_air_quality_url: str = (
        "https://air-quality-api.open-meteo.com/v1/air-quality"
    )
    source_timeout_seconds: float = 30.0
    forecast_days: int = 7
    air_quality_forecast_days: int = 5
    # A stored forecast older than this is refreshed when it is next requested
    forecast_max_age_seconds: int = 3 * 60 * 60
    # Districts per request when fetching forecasts for all of them
    forecast_batch_size: int = 50
    # The pilot reads a report published by the separate GRIB decoder.
    ecmwf_islamabad_report: Path | None = None
    ecmwf_meteogram_directory: Path | None = None
    # How often an open event stream looks for new events of an active run
    run_events_poll_seconds: float = 0.5
    # An event stream is closed after this long, however the run is doing
    run_events_max_stream_seconds: float = 15 * 60

    # Scheduled cycles. The worker starts one every interval, on boundaries
    # counted from midnight UTC; 0 turns the worker off
    cycle_interval_minutes: int = Field(default=180, ge=0)
    # A cycle still running after this long is failed; the worker also fails
    # runs left running for longer, which a crashed process leaves behind
    cycle_timeout_minutes: float = Field(default=60.0, gt=0)

    # Source quota, in weighted calls (estimated by ews.sources.usage). Defaults
    # are Open-Meteo's free tier. Requests outside a cycle are refused from the
    # warning fraction on, so the rest of each window is kept for monitoring
    quota_per_minute: float = Field(default=600, gt=0)
    quota_per_hour: float = Field(default=5_000, gt=0)
    quota_per_day: float = Field(default=10_000, gt=0)
    quota_per_month: float = Field(default=300_000, gt=0)
    quota_warning_fraction: float = Field(default=0.8, gt=0, le=1)

    # Language model. Unset values take the provider's default in ews.llm.gateway
    llm_provider: Literal["lm_studio", "groq"] = "lm_studio"
    llm_base_url: str | None = None
    # LM Studio answers with whichever model is loaded when this is unset
    llm_model: str | None = None
    # Required for Groq; LM Studio ignores it
    llm_api_key: SecretStr | None = None
    # Groq key; when set, Groq serves a run for which LM Studio is unavailable
    llm_fallback_api_key: SecretStr | None = None
    llm_temperature: float = Field(default=0.2, ge=0)
    # Budget for one model request, including waits on a rate limit
    llm_timeout_seconds: float = Field(default=120.0, gt=0)
    llm_max_concurrency: int | None = Field(default=None, ge=1)

    # Analyst agent. Signals beyond the limit keep their rule-based alert
    analyst_max_signals: int = Field(default=10, ge=0)
    # Model turns allowed for one signal, and the time they may take in all
    analyst_max_steps: int = Field(default=6, ge=1)
    analyst_time_budget_seconds: float = Field(default=120.0, gt=0)
    # Times the drafter may rewrite an alert that failed verification
    drafter_max_revisions: int = Field(default=2, ge=0)

    @field_validator("cors_allowed_origins")
    @classmethod
    def origins_are_explicit(cls, origins: list[str]) -> list[str]:
        if any(
            o.strip() == "*" or not o.startswith(("http://", "https://"))
            for o in origins
        ):
            raise ValueError("CORS origins must be explicit http(s) origins, never *")
        return origins

    @model_validator(mode="after")
    def groq_needs_a_key(self) -> Self:
        key = self.llm_api_key.get_secret_value() if self.llm_api_key else ""
        if self.llm_provider == "groq" and not key:
            raise ValueError(
                "EWS_LLM_API_KEY is required when EWS_LLM_PROVIDER is groq"
            )
        return self


@lru_cache
def get_settings() -> Settings:
    """Return the process-wide settings, loaded once."""
    return Settings()
