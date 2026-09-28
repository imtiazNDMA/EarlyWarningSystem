from collections.abc import Callable
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from threading import Lock

import pandas as pd

from domain.forecast import ForecastRun
from domain.hazard import HazardFinding
from domain.publication import OutboxMessage, SandboxPublication
from domain.warning import WarningEvent, WarningVersion
from repositories.keys import parse_cache_key


class InMemoryRepository:
    """Deterministic repository adapter for tests and local simulations."""

    def __init__(
        self,
        cache_time: int = 43200,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.cache_time = cache_time
        self.clock = clock or (lambda: datetime.now(UTC))
        self.weather: dict[str, dict] = {}
        self.alerts: dict[tuple[str, str, int], dict] = {}
        self.forecast_runs: dict[str, ForecastRun] = {}
        self.forecast_snapshots: dict[tuple[str, int, str], str] = {}
        self.refresh_leases: set[tuple[str, int]] = set()
        self.hazard_findings: dict[str, HazardFinding] = {}
        self.warning_events: dict[str, WarningEvent] = {}
        self.warning_versions: dict[tuple[str, int], WarningVersion] = {}
        self.warning_fingerprints: dict[str, str] = {}
        self.warning_audit_events: list[dict] = []
        self.sandbox_publications: dict[tuple[str, int], SandboxPublication] = {}
        self.sandbox_outbox: dict[str, OutboxMessage] = {}
        self._warning_lock = Lock()

    def initialize(self) -> None:
        return None

    def initialize_forecast_runs(self) -> None:
        return None

    def save_forecast_run(self, run: ForecastRun) -> bool:
        snapshot_key = (
            run.location.location_id,
            run.requested_days,
            run.checksum,
        )
        existing_id = self.forecast_snapshots.get(snapshot_key)
        if existing_id:
            existing = self.forecast_runs[existing_id]
            self.forecast_runs[existing_id] = ForecastRun(
                **{
                    **existing.__dict__,
                    "retrieved_at": run.retrieved_at,
                    "fresh_until": run.fresh_until,
                    "usable_until": run.usable_until,
                    "source_url": run.source_url,
                }
            )
            return False
        self.forecast_runs[run.run_id] = run
        self.forecast_snapshots[snapshot_key] = run.run_id
        return True

    def get_latest_forecast_run(
        self, location_id: str, forecast_days: int
    ) -> ForecastRun | None:
        matches = [
            run
            for run in self.forecast_runs.values()
            if run.location.location_id == location_id
            and run.requested_days == forecast_days
        ]
        return max(matches, key=lambda run: run.retrieved_at) if matches else None

    def acquire_refresh_lease(
        self, location_id: str, forecast_days: int, lease_seconds: int = 120
    ) -> bool:
        del lease_seconds
        key = (location_id, forecast_days)
        if key in self.refresh_leases:
            return False
        self.refresh_leases.add(key)
        return True

    def release_refresh_lease(self, location_id: str, forecast_days: int) -> None:
        self.refresh_leases.discard((location_id, forecast_days))

    def save_hazard_finding(self, finding: HazardFinding) -> bool:
        if finding.fingerprint in self.hazard_findings:
            return False
        self.hazard_findings[finding.fingerprint] = finding
        return True

    def get_hazard_finding(self, fingerprint: str) -> HazardFinding | None:
        return self.hazard_findings.get(fingerprint)

    def create_warning(
        self, event: WarningEvent, version: WarningVersion
    ) -> bool:
        with self._warning_lock:
            if event.dedupe_fingerprint in self.warning_fingerprints:
                return False
            self.warning_events[event.event_id] = event
            self.warning_versions[(event.event_id, version.version)] = version
            self.warning_fingerprints[event.dedupe_fingerprint] = event.event_id
            self.warning_audit_events.append(
                {
                    "event_id": event.event_id,
                    "version": version.version,
                    "action": "candidate_created",
                    "from_status": None,
                    "to_status": version.status.value,
                    "actor_id": version.created_by,
                    "actor_role": "system",
                    "reason": version.reason,
                    "occurred_at": version.created_at,
                    "source_run_ids": list(version.source_run_ids),
                    "snapshot": version.to_document(),
                }
            )
            return True

    def get_warning_event(self, event_id: str) -> WarningEvent | None:
        return self.warning_events.get(event_id)

    def get_warning_by_fingerprint(
        self, fingerprint: str
    ) -> WarningEvent | None:
        event_id = self.warning_fingerprints.get(fingerprint)
        return self.warning_events.get(event_id) if event_id else None

    def get_warning_version(
        self, event_id: str, version: int
    ) -> WarningVersion | None:
        return self.warning_versions.get((event_id, version))

    def list_warning_events(
        self, source_run_ids: set[str] | None = None
    ) -> list[WarningEvent]:
        events = list(self.warning_events.values())
        if source_run_ids is None:
            return events
        return [
            event
            for event in events
            if set(
                self.warning_versions[
                    (event.event_id, event.active_version)
                ].source_run_ids
            )
            & source_run_ids
        ]

    def save_warning_transition(
        self, event: WarningEvent, version: WarningVersion
    ) -> None:
        with self._warning_lock:
            current = self.warning_events.get(event.event_id)
            if current is None or current.active_version != version.supersedes_version:
                raise ValueError("warning event was concurrently modified")
            key = (event.event_id, version.version)
            if key in self.warning_versions:
                raise ValueError("warning version already exists")
            prior_status = self.warning_versions[
                (event.event_id, version.supersedes_version)
            ].status.value
            self.warning_versions[key] = version
            self.warning_events[event.event_id] = event
            self.warning_audit_events.append(
                {
                    "event_id": event.event_id,
                    "version": version.version,
                    "action": "status_transition",
                    "from_status": prior_status,
                    "to_status": version.status.value,
                    "actor_id": version.created_by,
                    "actor_role": (
                        version.approvals[-1].role.value
                        if version.approvals
                        else "system"
                    ),
                    "reason": version.reason,
                    "occurred_at": version.created_at,
                    "source_run_ids": list(version.source_run_ids),
                    "snapshot": version.to_document(),
                }
            )

    def list_warning_audit_events(self, event_id: str) -> list[dict]:
        return [
            deepcopy(item)
            for item in self.warning_audit_events
            if item["event_id"] == event_id
        ]

    def publish_warning_to_sandbox(
        self,
        event: WarningEvent,
        version: WarningVersion,
        publication: SandboxPublication,
        message: OutboxMessage,
    ) -> bool:
        with self._warning_lock:
            key = (publication.event_id, publication.warning_version)
            if key in self.sandbox_publications:
                return False
            current = self.warning_events.get(event.event_id)
            if current is None or current.active_version != version.supersedes_version:
                raise ValueError("warning event was concurrently modified")
            version_key = (event.event_id, version.version)
            if version_key in self.warning_versions:
                raise ValueError("warning version already exists")
            prior = self.warning_versions[
                (event.event_id, version.supersedes_version)
            ]
            self.warning_versions[version_key] = version
            self.warning_events[event.event_id] = event
            self.warning_audit_events.append(
                {
                    "event_id": event.event_id,
                    "version": version.version,
                    "action": "status_transition",
                    "from_status": prior.status.value,
                    "to_status": version.status.value,
                    "actor_id": version.created_by,
                    "actor_role": version.approvals[-1].role.value,
                    "reason": version.reason,
                    "occurred_at": version.created_at,
                    "source_run_ids": list(version.source_run_ids),
                    "snapshot": version.to_document(),
                }
            )
            self.sandbox_publications[key] = publication
            self.sandbox_outbox[message.message_id] = message
            return True

    def get_sandbox_publication(
        self, event_id: str, warning_version: int
    ) -> SandboxPublication | None:
        return self.sandbox_publications.get((event_id, warning_version))

    def list_sandbox_outbox(self) -> list[dict]:
        return [item.to_document() for item in self.sandbox_outbox.values()]

    def ping(self) -> None:
        return None

    def _times(self) -> tuple[datetime, datetime]:
        now = self.clock()
        return now, now + timedelta(seconds=self.cache_time)

    def _active(self, document: dict) -> bool:
        return document["expires_at"] > self.clock()

    def get_weather_cache(self, cache_key: str) -> pd.DataFrame | None:
        document = self.weather.get(cache_key)
        if not document or not self._active(document):
            return None
        return pd.DataFrame.from_records(deepcopy(document["payload"]))

    def set_weather_cache(self, cache_key: str, dataframe: pd.DataFrame) -> None:
        created_at, expires_at = self._times()
        self.weather[cache_key] = {
            "payload": dataframe.to_dict(orient="records"),
            "created_at": created_at,
            "expires_at": expires_at,
            "scope": parse_cache_key(cache_key),
        }

    def get_raw_weather_cache(self, cache_key: str):
        document = self.weather.get(cache_key)
        if not document or not self._active(document):
            return None
        return deepcopy(document["payload"]), document["created_at"]

    def set_raw_weather_cache(self, cache_key: str, data: dict) -> None:
        created_at, expires_at = self._times()
        self.weather[cache_key] = {
            "payload": deepcopy(data),
            "created_at": created_at,
            "expires_at": expires_at,
            "scope": parse_cache_key(cache_key),
        }

    def get_raw_weather_cache_batch(self, cache_keys: list[str]) -> dict:
        return {
            key: value
            for key in cache_keys
            if (value := self.get_raw_weather_cache(key)) is not None
        }

    def save_alert(
        self, province: str, district: str, forecast_days: int, alert_text: str
    ) -> None:
        created_at, expires_at = self._times()
        self.alerts[(province, district, forecast_days)] = {
            "alert_text": alert_text,
            "created_at": created_at,
            "expires_at": expires_at,
        }

    def get_alert(self, province: str, district: str, forecast_days: int) -> str | None:
        document = self.alerts.get((province, district, forecast_days))
        if not document or not self._active(document):
            return None
        return document["alert_text"]

    def get_all_alerts(self, forecast_days: int) -> dict[str, dict[str, str]]:
        results: dict[str, dict[str, str]] = {}
        for (province, district, days), document in self.alerts.items():
            if days == forecast_days and self._active(document):
                results.setdefault(province, {})[district] = document["alert_text"]
        return results

    def get_alerts_batch(self, keys: list[tuple[str, str, int]]) -> dict:
        return {
            key: value for key in keys if (value := self.get_alert(*key)) is not None
        }

    def purge_cache(
        self, province: str, districts: list[str], forecast_days: int
    ) -> int:
        district_set = set(districts)
        alert_keys = [
            key
            for key in self.alerts
            if key[0] == province
            and key[2] == forecast_days
            and (not district_set or key[1] in district_set)
        ]
        weather_keys = [
            key
            for key, document in self.weather.items()
            if document["scope"].province == province
            and document["scope"].forecast_days == forecast_days
            and (not district_set or document["scope"].district in district_set)
        ]
        for key in alert_keys:
            del self.alerts[key]
        for key in weather_keys:
            del self.weather[key]
        return len(alert_keys) + len(weather_keys)

    def get_cache_stats(self) -> dict[str, int]:
        now = self.clock()
        return {
            "weather_cache_count": sum(
                document["expires_at"] > now for document in self.weather.values()
            ),
            "alerts_count": sum(
                document["expires_at"] > now for document in self.alerts.values()
            ),
            "expired_weather_count": sum(
                document["expires_at"] <= now for document in self.weather.values()
            ),
            "expired_alerts_count": sum(
                document["expires_at"] <= now for document in self.alerts.values()
            ),
        }

    def cleanup_expired_cache(self) -> int:
        now = self.clock()
        weather_keys = [
            key for key, value in self.weather.items() if value["expires_at"] <= now
        ]
        alert_keys = [
            key for key, value in self.alerts.items() if value["expires_at"] <= now
        ]
        for key in weather_keys:
            del self.weather[key]
        for key in alert_keys:
            del self.alerts[key]
        return len(weather_keys) + len(alert_keys)
