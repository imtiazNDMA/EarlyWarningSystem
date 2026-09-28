from datetime import UTC, datetime, timedelta

import pandas as pd
from pymongo import ASCENDING, MongoClient, ReturnDocument
from pymongo.errors import DuplicateKeyError

from domain.forecast import ForecastRun
from domain.hazard import HazardFinding
from domain.publication import OutboxMessage, SandboxPublication
from domain.warning import WarningEvent, WarningVersion
from repositories.keys import parse_cache_key


class MongoRepository:
    """MongoDB adapter for cache and alert persistence."""

    def __init__(
        self,
        uri: str,
        database_name: str,
        cache_time: int = 43200,
        timeout_ms: int = 5000,
    ) -> None:
        self.cache_time = cache_time
        self.client = MongoClient(
            uri,
            serverSelectionTimeoutMS=timeout_ms,
            connectTimeoutMS=timeout_ms,
            tz_aware=True,
        )
        database = self.client[database_name]
        self.weather = database["weather_cache"]
        self.alerts = database["alerts"]
        self.forecast_runs = database["forecast_runs"]
        self.refresh_leases = database["forecast_refresh_leases"]
        self.hazard_findings = database["hazard_findings"]
        self.warning_events = database["warning_events"]
        self.warning_versions = database["warning_versions"]
        self.warning_audit_events = database["warning_audit_events"]
        self.sandbox_publications = database["sandbox_publications"]
        self.sandbox_outbox = database["sandbox_delivery_outbox"]

    def initialize(self) -> None:
        self.ping()
        self.weather.create_index(
            [("expires_at", ASCENDING)], expireAfterSeconds=0, name="ttl_weather_cache"
        )
        self.weather.create_index(
            [
                ("province", ASCENDING),
                ("forecast_days", ASCENDING),
                ("district", ASCENDING),
            ],
            name="weather_scope_lookup",
        )
        self.alerts.create_index(
            [
                ("province", ASCENDING),
                ("district", ASCENDING),
                ("forecast_days", ASCENDING),
            ],
            unique=True,
            name="uq_alert_scope",
        )
        self.alerts.create_index(
            [("expires_at", ASCENDING)], expireAfterSeconds=0, name="ttl_alerts"
        )
        self.initialize_forecast_runs()
        self.initialize_warning_storage()

    def initialize_forecast_runs(self) -> None:
        self.forecast_runs.create_index(
            [("run_id", ASCENDING)], unique=True, name="uq_forecast_run_id"
        )
        self.forecast_runs.create_index(
            [
                ("location.location_id", ASCENDING),
                ("requested_days", ASCENDING),
                ("retrieved_at", -1),
            ],
            name="latest_forecast_run",
        )
        self.forecast_runs.create_index(
            [
                ("location.location_id", ASCENDING),
                ("requested_days", ASCENDING),
                ("checksum", ASCENDING),
            ],
            unique=True,
            name="uq_forecast_snapshot",
        )
        self.refresh_leases.create_index(
            [("expires_at", ASCENDING)],
            expireAfterSeconds=0,
            name="ttl_forecast_refresh_leases",
        )

    def initialize_warning_storage(self) -> None:
        self.hazard_findings.create_index(
            [("fingerprint", ASCENDING)],
            unique=True,
            name="uq_hazard_finding_fingerprint",
        )
        self.hazard_findings.create_index(
            [("location.location_id", ASCENDING), ("onset", ASCENDING)],
            name="hazard_location_onset",
        )
        self.warning_events.create_index(
            [("event_id", ASCENDING)], unique=True, name="uq_warning_event_id"
        )
        self.warning_events.create_index(
            [("dedupe_fingerprint", ASCENDING)],
            unique=True,
            name="uq_warning_event_fingerprint",
        )
        self.warning_versions.create_index(
            [("event_id", ASCENDING), ("version", ASCENDING)],
            unique=True,
            name="uq_warning_event_version",
        )
        self.warning_audit_events.create_index(
            [("event_id", ASCENDING), ("version", ASCENDING)],
            unique=True,
            name="uq_warning_audit_event_version",
        )
        self.sandbox_publications.create_index(
            [("event_id", ASCENDING), ("warning_version", ASCENDING)],
            unique=True,
            name="uq_sandbox_publication_version",
        )
        self.sandbox_outbox.create_index(
            [("message_id", ASCENDING)],
            unique=True,
            name="uq_sandbox_outbox_message",
        )

    def save_forecast_run(self, run: ForecastRun) -> bool:
        try:
            self.forecast_runs.insert_one(run.to_document())
            return True
        except DuplicateKeyError:
            self.forecast_runs.update_one(
                {
                    "location.location_id": run.location.location_id,
                    "requested_days": run.requested_days,
                    "checksum": run.checksum,
                },
                {
                    "$set": {
                        "retrieved_at": run.retrieved_at,
                        "fresh_until": run.fresh_until,
                        "usable_until": run.usable_until,
                        "source_url": run.source_url,
                    }
                },
            )
            return False

    def get_latest_forecast_run(
        self, location_id: str, forecast_days: int
    ) -> ForecastRun | None:
        document = self.forecast_runs.find_one(
            {
                "location.location_id": location_id,
                "requested_days": forecast_days,
            },
            sort=[("retrieved_at", -1)],
        )
        return ForecastRun.from_document(document) if document else None

    def acquire_refresh_lease(
        self, location_id: str, forecast_days: int, lease_seconds: int = 120
    ) -> bool:
        now = datetime.now(UTC)
        key = f"{location_id}:{forecast_days}"
        try:
            document = self.refresh_leases.find_one_and_update(
                {
                    "_id": key,
                    "$or": [
                        {"expires_at": {"$lte": now}},
                        {"expires_at": {"$exists": False}},
                    ],
                },
                {
                    "$set": {
                        "location_id": location_id,
                        "forecast_days": forecast_days,
                        "expires_at": now + timedelta(seconds=lease_seconds),
                    }
                },
                upsert=True,
                return_document=ReturnDocument.AFTER,
            )
            return document is not None
        except DuplicateKeyError:
            return False

    def release_refresh_lease(self, location_id: str, forecast_days: int) -> None:
        self.refresh_leases.delete_one({"_id": f"{location_id}:{forecast_days}"})

    def save_hazard_finding(self, finding: HazardFinding) -> bool:
        try:
            self.hazard_findings.insert_one(finding.to_document())
            return True
        except DuplicateKeyError:
            return False

    def get_hazard_finding(self, fingerprint: str) -> HazardFinding | None:
        document = self.hazard_findings.find_one({"fingerprint": fingerprint})
        return HazardFinding.from_document(document) if document else None

    def create_warning(
        self, event: WarningEvent, version: WarningVersion
    ) -> bool:
        try:
            self.warning_events.insert_one(event.to_document())
            try:
                self.warning_versions.insert_one(version.to_document())
                self.warning_audit_events.insert_one(
                    self._audit_document(version, None, "candidate_created")
                )
            except Exception:
                self.warning_events.delete_one(
                    {
                        "event_id": event.event_id,
                        "dedupe_fingerprint": event.dedupe_fingerprint,
                        "active_version": event.active_version,
                    }
                )
                raise
            return True
        except DuplicateKeyError:
            return False

    def get_warning_event(self, event_id: str) -> WarningEvent | None:
        document = self.warning_events.find_one({"event_id": event_id})
        return WarningEvent.from_document(document) if document else None

    def get_warning_by_fingerprint(
        self, fingerprint: str
    ) -> WarningEvent | None:
        document = self.warning_events.find_one(
            {"dedupe_fingerprint": fingerprint}
        )
        return WarningEvent.from_document(document) if document else None

    def get_warning_version(
        self, event_id: str, version: int
    ) -> WarningVersion | None:
        document = self.warning_versions.find_one(
            {"event_id": event_id, "version": version}
        )
        return WarningVersion.from_document(document) if document else None

    def list_warning_events(
        self, source_run_ids: set[str] | None = None
    ) -> list[WarningEvent]:
        if source_run_ids is None:
            documents = self.warning_events.find({})
        else:
            version_documents = self.warning_versions.find(
                {"source_run_ids": {"$in": list(source_run_ids)}}
            )
            event_ids = {document["event_id"] for document in version_documents}
            documents = self.warning_events.find({"event_id": {"$in": list(event_ids)}})
        return [WarningEvent.from_document(document) for document in documents]

    def save_warning_transition(
        self, event: WarningEvent, version: WarningVersion
    ) -> None:
        try:
            self.warning_versions.insert_one(version.to_document())
            prior = self.get_warning_version(
                version.event_id, version.supersedes_version
            )
            self.warning_audit_events.insert_one(
                self._audit_document(
                    version,
                    prior.status.value if prior else None,
                    "status_transition",
                )
            )
        except DuplicateKeyError as exc:
            raise ValueError("warning version already exists") from exc
        result = self.warning_events.update_one(
            {
                "event_id": event.event_id,
                "active_version": version.supersedes_version,
            },
            {
                "$set": {
                    "active_version": event.active_version,
                    "current_status": event.current_status.value,
                    "updated_at": event.updated_at,
                }
            },
        )
        if result.modified_count != 1:
            self.warning_versions.delete_one(
                {"event_id": version.event_id, "version": version.version}
            )
            self.warning_audit_events.delete_one(
                {"event_id": version.event_id, "version": version.version}
            )
            raise ValueError("warning event was concurrently modified")

    @staticmethod
    def _audit_document(
        version: WarningVersion, from_status: str | None, action: str
    ) -> dict:
        return {
            "event_id": version.event_id,
            "version": version.version,
            "action": action,
            "from_status": from_status,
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

    def list_warning_audit_events(self, event_id: str) -> list[dict]:
        return list(
            self.warning_audit_events.find(
                {"event_id": event_id}, {"_id": 0}, sort=[("version", 1)]
            )
        )

    def publish_warning_to_sandbox(
        self,
        event: WarningEvent,
        version: WarningVersion,
        publication: SandboxPublication,
        message: OutboxMessage,
    ) -> bool:
        del event, version, publication, message
        raise RuntimeError(
            "atomic sandbox publication requires the PostgreSQL repository"
        )

    def get_sandbox_publication(
        self, event_id: str, warning_version: int
    ) -> SandboxPublication | None:
        document = self.sandbox_publications.find_one(
            {"event_id": event_id, "warning_version": warning_version}
        )
        return SandboxPublication.from_document(document) if document else None

    def list_sandbox_outbox(self) -> list[dict]:
        return list(self.sandbox_outbox.find({}, {"_id": 0}, sort=[("created_at", 1)]))

    def ping(self) -> None:
        self.client.admin.command("ping")

    def _times(self) -> tuple[datetime, datetime]:
        now = datetime.now(UTC)
        return now, now + timedelta(seconds=self.cache_time)

    def get_weather_cache(self, cache_key: str) -> pd.DataFrame | None:
        document = self.weather.find_one(
            {
                "_id": cache_key,
                "kind": "dataframe",
                "expires_at": {"$gt": datetime.now(UTC)},
            }
        )
        return (
            pd.DataFrame.from_records(document["payload"])
            if document is not None
            else None
        )

    def _weather_document(self, cache_key: str, payload, kind: str) -> dict:
        created_at, expires_at = self._times()
        scope = parse_cache_key(cache_key)
        return {
            "_id": cache_key,
            "kind": kind,
            "payload": payload,
            "created_at": created_at,
            "expires_at": expires_at,
            "province": scope.province,
            "district": scope.district,
            "forecast_days": scope.forecast_days,
            "purpose": scope.purpose,
            "schema_version": 1,
        }

    def set_weather_cache(self, cache_key: str, dataframe: pd.DataFrame) -> None:
        self.weather.replace_one(
            {"_id": cache_key},
            self._weather_document(
                cache_key, dataframe.to_dict(orient="records"), "dataframe"
            ),
            upsert=True,
        )

    def get_raw_weather_cache(self, cache_key: str):
        document = self.weather.find_one(
            {"_id": cache_key, "kind": "raw", "expires_at": {"$gt": datetime.now(UTC)}}
        )
        if document is None:
            return None
        return document["payload"], document["created_at"]

    def set_raw_weather_cache(self, cache_key: str, data: dict) -> None:
        self.weather.replace_one(
            {"_id": cache_key},
            self._weather_document(cache_key, data, "raw"),
            upsert=True,
        )

    def get_raw_weather_cache_batch(self, cache_keys: list[str]) -> dict:
        if not cache_keys:
            return {}
        documents = self.weather.find(
            {
                "_id": {"$in": cache_keys},
                "kind": "raw",
                "expires_at": {"$gt": datetime.now(UTC)},
            }
        )
        return {
            document["_id"]: (document["payload"], document["created_at"])
            for document in documents
        }

    def save_alert(
        self, province: str, district: str, forecast_days: int, alert_text: str
    ) -> None:
        created_at, expires_at = self._times()
        identity = {
            "province": province,
            "district": district,
            "forecast_days": forecast_days,
        }
        self.alerts.replace_one(
            identity,
            {
                **identity,
                "alert_text": alert_text,
                "created_at": created_at,
                "expires_at": expires_at,
                "schema_version": 1,
            },
            upsert=True,
        )

    def get_alert(self, province: str, district: str, forecast_days: int) -> str | None:
        document = self.alerts.find_one(
            {
                "province": province,
                "district": district,
                "forecast_days": forecast_days,
                "expires_at": {"$gt": datetime.now(UTC)},
            }
        )
        return document["alert_text"] if document else None

    def get_all_alerts(self, forecast_days: int) -> dict[str, dict[str, str]]:
        results: dict[str, dict[str, str]] = {}
        for document in self.alerts.find(
            {"forecast_days": forecast_days, "expires_at": {"$gt": datetime.now(UTC)}}
        ):
            results.setdefault(document["province"], {})[document["district"]] = (
                document["alert_text"]
            )
        return results

    def get_alerts_batch(self, keys: list[tuple[str, str, int]]) -> dict:
        if not keys:
            return {}
        clauses = [
            {"province": province, "district": district, "forecast_days": days}
            for province, district, days in set(keys)
        ]
        documents = self.alerts.find(
            {"$or": clauses, "expires_at": {"$gt": datetime.now(UTC)}}
        )
        return {
            (
                document["province"],
                document["district"],
                document["forecast_days"],
            ): document["alert_text"]
            for document in documents
        }

    def purge_cache(
        self, province: str, districts: list[str], forecast_days: int
    ) -> int:
        scope: dict = {"province": province, "forecast_days": forecast_days}
        if districts:
            scope["district"] = {"$in": districts}
        alert_result = self.alerts.delete_many(scope)
        weather_result = self.weather.delete_many(scope)
        return alert_result.deleted_count + weather_result.deleted_count

    def get_cache_stats(self) -> dict[str, int]:
        now = datetime.now(UTC)
        return {
            "weather_cache_count": self.weather.count_documents(
                {"expires_at": {"$gt": now}}
            ),
            "alerts_count": self.alerts.count_documents({"expires_at": {"$gt": now}}),
            "expired_weather_count": self.weather.count_documents(
                {"expires_at": {"$lte": now}}
            ),
            "expired_alerts_count": self.alerts.count_documents(
                {"expires_at": {"$lte": now}}
            ),
        }

    def cleanup_expired_cache(self) -> int:
        now = datetime.now(UTC)
        weather_result = self.weather.delete_many({"expires_at": {"$lte": now}})
        alert_result = self.alerts.delete_many({"expires_at": {"$lte": now}})
        return weather_result.deleted_count + alert_result.deleted_count
