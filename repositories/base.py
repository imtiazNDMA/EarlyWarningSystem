from typing import Protocol

import pandas as pd

from domain.forecast import ForecastRun
from domain.hazard import HazardFinding
from domain.publication import OutboxMessage, SandboxPublication
from domain.warning import WarningEvent, WarningVersion


class Repository(Protocol):
    """Persistence interface used by weather, alert, and map modules."""

    def initialize(self) -> None: ...

    def ping(self) -> None: ...

    def get_weather_cache(self, cache_key: str) -> pd.DataFrame | None: ...

    def set_weather_cache(self, cache_key: str, dataframe: pd.DataFrame) -> None: ...

    def get_raw_weather_cache(self, cache_key: str): ...

    def set_raw_weather_cache(self, cache_key: str, data: dict) -> None: ...

    def get_raw_weather_cache_batch(self, cache_keys: list[str]) -> dict: ...

    def save_alert(
        self, province: str, district: str, forecast_days: int, alert_text: str
    ) -> None: ...

    def get_alert(
        self, province: str, district: str, forecast_days: int
    ) -> str | None: ...

    def get_all_alerts(self, forecast_days: int) -> dict[str, dict[str, str]]: ...

    def get_alerts_batch(self, keys: list[tuple[str, str, int]]) -> dict: ...

    def purge_cache(
        self, province: str, districts: list[str], forecast_days: int
    ) -> int: ...

    def get_cache_stats(self) -> dict[str, int]: ...

    def cleanup_expired_cache(self) -> int: ...

    def get_latest_forecast_run(
        self, location_id: str, forecast_days: int
    ) -> ForecastRun | None: ...

    def save_hazard_finding(self, finding: HazardFinding) -> bool: ...

    def get_hazard_finding(self, fingerprint: str) -> HazardFinding | None: ...

    def create_warning(
        self, event: WarningEvent, version: WarningVersion
    ) -> bool: ...

    def get_warning_event(self, event_id: str) -> WarningEvent | None: ...

    def get_warning_by_fingerprint(
        self, fingerprint: str
    ) -> WarningEvent | None: ...

    def get_warning_version(
        self, event_id: str, version: int
    ) -> WarningVersion | None: ...

    def list_warning_events(
        self, source_run_ids: set[str] | None = None
    ) -> list[WarningEvent]: ...

    def save_warning_transition(
        self, event: WarningEvent, version: WarningVersion
    ) -> None: ...

    def list_warning_audit_events(self, event_id: str) -> list[dict]: ...

    def publish_warning_to_sandbox(
        self,
        event: WarningEvent,
        version: WarningVersion,
        publication: SandboxPublication,
        message: OutboxMessage,
    ) -> bool: ...

    def get_sandbox_publication(
        self, event_id: str, warning_version: int
    ) -> SandboxPublication | None: ...

    def list_sandbox_outbox(self) -> list[dict]: ...
