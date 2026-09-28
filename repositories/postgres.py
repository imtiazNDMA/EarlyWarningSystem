"""PostgreSQL/PostGIS repository adapter."""

import json
from datetime import UTC, datetime, timedelta
from typing import Any

import pandas as pd
import psycopg
from psycopg import Connection
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from domain.forecast import ForecastRun
from domain.hazard import HazardFinding
from domain.publication import OutboxMessage, SandboxPublication
from domain.warning import WarningEvent, WarningVersion
from repositories.keys import parse_cache_key


class PostgresRepository:
    """Persist operational records transactionally in PostgreSQL/PostGIS."""

    def __init__(
        self,
        database_url: str,
        cache_time: int = 43200,
        connect_timeout: int = 5,
    ) -> None:
        self.database_url = database_url
        self.cache_time = cache_time
        self.connect_timeout = connect_timeout

    def _connect(self) -> Connection:
        return psycopg.connect(
            self.database_url,
            connect_timeout=self.connect_timeout,
            row_factory=dict_row,
        )

    @staticmethod
    def _jsonb(document: Any) -> Jsonb:
        """Convert datetimes and tuples into a JSON-safe snapshot."""
        return Jsonb(json.loads(json.dumps(document, default=str)))

    def initialize(self) -> None:
        self.ping()
        with self._connect() as connection, connection.cursor() as cursor:
            cursor.execute(
                "SELECT version FROM schema_migrations ORDER BY version DESC LIMIT 1"
            )
            row = cursor.fetchone()
            if row is None:
                raise RuntimeError("PostgreSQL schema migrations have not been applied")

    def initialize_forecast_runs(self) -> None:
        self.initialize()

    def ping(self) -> None:
        with self._connect() as connection, connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()

    def _times(self) -> tuple[datetime, datetime]:
        now = datetime.now(UTC)
        return now, now + timedelta(seconds=self.cache_time)

    def _set_weather(self, cache_key: str, payload: Any, kind: str) -> None:
        created_at, expires_at = self._times()
        self.import_weather_cache(
            cache_key, payload, kind, created_at, expires_at
        )

    def import_weather_cache(
        self,
        cache_key: str,
        payload: Any,
        kind: str,
        created_at: datetime,
        expires_at: datetime,
    ) -> None:
        """Import a cache record while preserving its source validity window."""
        scope = parse_cache_key(cache_key)
        with self._connect() as connection, connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO weather_cache (
                    cache_key, kind, payload, province, district, forecast_days,
                    purpose, created_at, expires_at
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (cache_key) DO UPDATE SET
                    kind = EXCLUDED.kind, payload = EXCLUDED.payload,
                    province = EXCLUDED.province, district = EXCLUDED.district,
                    forecast_days = EXCLUDED.forecast_days,
                    purpose = EXCLUDED.purpose, created_at = EXCLUDED.created_at,
                    expires_at = EXCLUDED.expires_at
                """,
                (
                    cache_key,
                    kind,
                    self._jsonb(payload),
                    scope.province,
                    scope.district,
                    scope.forecast_days,
                    scope.purpose,
                    created_at,
                    expires_at,
                ),
            )

    def get_weather_cache(self, cache_key: str) -> pd.DataFrame | None:
        with self._connect() as connection, connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT payload FROM weather_cache
                WHERE cache_key = %s AND kind = 'dataframe' AND expires_at > now()
                """,
                (cache_key,),
            )
            row = cursor.fetchone()
        return pd.DataFrame.from_records(row["payload"]) if row else None

    def set_weather_cache(self, cache_key: str, dataframe: pd.DataFrame) -> None:
        self._set_weather(cache_key, dataframe.to_dict(orient="records"), "dataframe")

    def get_raw_weather_cache(self, cache_key: str):
        with self._connect() as connection, connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT payload, created_at FROM weather_cache
                WHERE cache_key = %s AND kind = 'raw' AND expires_at > now()
                """,
                (cache_key,),
            )
            row = cursor.fetchone()
        return (row["payload"], row["created_at"]) if row else None

    def set_raw_weather_cache(self, cache_key: str, data: dict) -> None:
        self._set_weather(cache_key, data, "raw")

    def get_raw_weather_cache_batch(self, cache_keys: list[str]) -> dict:
        if not cache_keys:
            return {}
        with self._connect() as connection, connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT cache_key, payload, created_at FROM weather_cache
                WHERE cache_key = ANY(%s) AND kind = 'raw' AND expires_at > now()
                """,
                (cache_keys,),
            )
            return {
                row["cache_key"]: (row["payload"], row["created_at"])
                for row in cursor.fetchall()
            }

    def save_alert(
        self, province: str, district: str, forecast_days: int, alert_text: str
    ) -> None:
        created_at, expires_at = self._times()
        self.import_alert(
            province,
            district,
            forecast_days,
            alert_text,
            created_at,
            expires_at,
        )

    def import_alert(
        self,
        province: str,
        district: str,
        forecast_days: int,
        alert_text: str,
        created_at: datetime,
        expires_at: datetime,
    ) -> None:
        """Import an alert while preserving its source validity window."""
        with self._connect() as connection, connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO alerts (
                    province, district, forecast_days, alert_text,
                    created_at, expires_at
                ) VALUES (%s, %s, %s, %s, %s, %s)
                ON CONFLICT (province, district, forecast_days) DO UPDATE SET
                    alert_text = EXCLUDED.alert_text,
                    created_at = EXCLUDED.created_at,
                    expires_at = EXCLUDED.expires_at
                """,
                (
                    province,
                    district,
                    forecast_days,
                    alert_text,
                    created_at,
                    expires_at,
                ),
            )

    def get_alert(self, province: str, district: str, forecast_days: int) -> str | None:
        with self._connect() as connection, connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT alert_text FROM alerts
                WHERE province = %s AND district = %s AND forecast_days = %s
                    AND expires_at > now()
                """,
                (province, district, forecast_days),
            )
            row = cursor.fetchone()
        return row["alert_text"] if row else None

    def get_all_alerts(self, forecast_days: int) -> dict[str, dict[str, str]]:
        with self._connect() as connection, connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT province, district, alert_text FROM alerts
                WHERE forecast_days = %s AND expires_at > now()
                """,
                (forecast_days,),
            )
            results: dict[str, dict[str, str]] = {}
            for row in cursor.fetchall():
                results.setdefault(row["province"], {})[row["district"]] = row[
                    "alert_text"
                ]
            return results

    def get_alerts_batch(self, keys: list[tuple[str, str, int]]) -> dict:
        if not keys:
            return {}
        unique_keys = sorted(set(keys))
        placeholders = ", ".join(["(%s, %s, %s)"] * len(unique_keys))
        parameters = tuple(value for key in unique_keys for value in key)
        with self._connect() as connection, connection.cursor() as cursor:
            cursor.execute(
                f"""
                SELECT alert.province, alert.district, alert.forecast_days,
                    alert.alert_text
                FROM alerts alert
                JOIN (VALUES {placeholders})
                    AS requested(province, district, forecast_days)
                    ON requested.province = alert.province
                    AND requested.district = alert.district
                    AND requested.forecast_days = alert.forecast_days
                WHERE alert.expires_at > now()
                """,  # noqa: S608
                parameters,
            )
            return {
                (row["province"], row["district"], row["forecast_days"]): row[
                    "alert_text"
                ]
                for row in cursor.fetchall()
            }

    def purge_cache(
        self, province: str, districts: list[str], forecast_days: int
    ) -> int:
        district_filter = "AND district = ANY(%s)" if districts else ""
        parameters: tuple[Any, ...] = (
            (province, forecast_days, districts)
            if districts
            else (province, forecast_days)
        )
        with self._connect() as connection, connection.cursor() as cursor:
            cursor.execute(
                f"""DELETE FROM alerts WHERE province = %s AND forecast_days = %s
                {district_filter}""",  # noqa: S608
                parameters,
            )
            count = cursor.rowcount
            cursor.execute(
                f"""DELETE FROM weather_cache
                WHERE province = %s AND forecast_days = %s {district_filter}""",  # noqa: S608
                parameters,
            )
            return count + cursor.rowcount

    def get_cache_stats(self) -> dict[str, int]:
        with self._connect() as connection, connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT
                    (SELECT count(*) FROM weather_cache WHERE expires_at > now())
                        AS weather_cache_count,
                    (SELECT count(*) FROM alerts WHERE expires_at > now())
                        AS alerts_count,
                    (SELECT count(*) FROM weather_cache WHERE expires_at <= now())
                        AS expired_weather_count,
                    (SELECT count(*) FROM alerts WHERE expires_at <= now())
                        AS expired_alerts_count
                """
            )
            return dict(cursor.fetchone())

    def cleanup_expired_cache(self) -> int:
        with self._connect() as connection, connection.cursor() as cursor:
            cursor.execute("DELETE FROM weather_cache WHERE expires_at <= now()")
            count = cursor.rowcount
            cursor.execute("DELETE FROM alerts WHERE expires_at <= now()")
            return count + cursor.rowcount

    def save_forecast_run(self, run: ForecastRun) -> bool:
        document = run.to_document()
        with self._connect() as connection, connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO forecast_runs (
                    run_id, provider, location_id, province, district, location,
                    timezone, requested_days, retrieved_at, fresh_until,
                    usable_until, payload, quality, checksum, source_url,
                    schema_version, corroboration
                ) VALUES (
                    %s, %s, %s, %s, %s, ST_SetSRID(ST_MakePoint(%s, %s), 4326),
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
                )
                ON CONFLICT (location_id, requested_days, checksum) DO UPDATE SET
                    retrieved_at = EXCLUDED.retrieved_at,
                    fresh_until = EXCLUDED.fresh_until,
                    usable_until = EXCLUDED.usable_until,
                    source_url = EXCLUDED.source_url
                RETURNING (xmax = 0) AS inserted
                """,
                (
                    run.run_id,
                    run.provider,
                    run.location.location_id,
                    run.location.province,
                    run.location.district,
                    run.location.longitude,
                    run.location.latitude,
                    run.location.timezone,
                    run.requested_days,
                    run.retrieved_at,
                    run.fresh_until,
                    run.usable_until,
                    self._jsonb(run.payload),
                    self._jsonb(document["quality"]),
                    run.checksum,
                    run.source_url,
                    run.schema_version,
                    self._jsonb(document["corroboration"])
                    if document.get("corroboration")
                    else None,
                ),
            )
            return cursor.fetchone()["inserted"]

    def get_latest_forecast_run(
        self, location_id: str, forecast_days: int
    ) -> ForecastRun | None:
        with self._connect() as connection, connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT run_id, provider, location_id, province, district,
                    ST_Y(location) AS latitude, ST_X(location) AS longitude,
                    timezone, requested_days, retrieved_at, fresh_until,
                    usable_until, payload, quality, checksum, source_url,
                    schema_version, corroboration
                FROM forecast_runs
                WHERE location_id = %s AND requested_days = %s
                ORDER BY retrieved_at DESC LIMIT 1
                """,
                (location_id, forecast_days),
            )
            row = cursor.fetchone()
        if row is None:
            return None
        return ForecastRun.from_document(
            {
                **row,
                "location": {
                    "location_id": row["location_id"],
                    "province": row["province"],
                    "district": row["district"],
                    "latitude": row["latitude"],
                    "longitude": row["longitude"],
                    "timezone": row["timezone"],
                },
            }
        )

    def acquire_refresh_lease(
        self, location_id: str, forecast_days: int, lease_seconds: int = 120
    ) -> bool:
        expires_at = datetime.now(UTC) + timedelta(seconds=lease_seconds)
        with self._connect() as connection, connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO forecast_refresh_leases (
                    location_id, forecast_days, expires_at
                ) VALUES (%s, %s, %s)
                ON CONFLICT (location_id, forecast_days) DO UPDATE SET
                    expires_at = EXCLUDED.expires_at
                WHERE forecast_refresh_leases.expires_at <= now()
                RETURNING location_id
                """,
                (location_id, forecast_days, expires_at),
            )
            return cursor.fetchone() is not None

    def release_refresh_lease(self, location_id: str, forecast_days: int) -> None:
        with self._connect() as connection, connection.cursor() as cursor:
            cursor.execute(
                """DELETE FROM forecast_refresh_leases
                WHERE location_id = %s AND forecast_days = %s""",
                (location_id, forecast_days),
            )

    def save_hazard_finding(self, finding: HazardFinding) -> bool:
        with self._connect() as connection, connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO hazard_findings (
                    fingerprint, finding_id, location_id, onset, document
                ) VALUES (%s, %s, %s, %s, %s)
                ON CONFLICT (fingerprint) DO NOTHING
                RETURNING fingerprint
                """,
                (
                    finding.fingerprint,
                    finding.finding_id,
                    finding.location.location_id,
                    finding.onset,
                    self._jsonb(finding.to_document()),
                ),
            )
            return cursor.fetchone() is not None

    def get_hazard_finding(self, fingerprint: str) -> HazardFinding | None:
        with self._connect() as connection, connection.cursor() as cursor:
            cursor.execute(
                "SELECT document FROM hazard_findings WHERE fingerprint = %s",
                (fingerprint,),
            )
            row = cursor.fetchone()
        return HazardFinding.from_document(row["document"]) if row else None

    def create_warning(
        self, event: WarningEvent, version: WarningVersion
    ) -> bool:
        try:
            with self._connect() as connection, connection.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO warning_events (
                        event_id, dedupe_fingerprint, active_version,
                        current_status, created_at, updated_at, document
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        event.event_id,
                        event.dedupe_fingerprint,
                        event.active_version,
                        event.current_status.value,
                        event.created_at,
                        event.updated_at,
                        self._jsonb(event.to_document()),
                    ),
                )
                self._insert_warning_version(cursor, version)
                self._insert_audit_event(
                    cursor, version, None, "candidate_created"
                )
            return True
        except psycopg.errors.UniqueViolation:
            return False

    @staticmethod
    def _insert_warning_version(cursor, version: WarningVersion) -> None:
        cursor.execute(
            """
            INSERT INTO warning_versions (
                event_id, version, status, created_at, document,
                finding_id, finding_fingerprint, hazard_type, severity,
                certainty, urgency, location_id, onset, expiry, rule_version,
                created_by, reason, supersedes_version
            ) VALUES (
                %s, %s, %s, %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s, %s, %s, %s, %s
            )
            """,
            (
                version.event_id,
                version.version,
                version.status.value,
                version.created_at,
                PostgresRepository._jsonb(version.to_document()),
                version.finding_id,
                version.finding_fingerprint,
                version.hazard_type.value,
                version.severity.value,
                version.certainty.value,
                version.urgency.value,
                version.location_id,
                version.onset,
                version.expiry,
                version.rule_version,
                version.created_by,
                version.reason,
                version.supersedes_version,
            ),
        )
        cursor.executemany(
            """INSERT INTO warning_source_runs (
                event_id, version, source_run_id
            ) VALUES (%s, %s, %s)""",
            [
                (version.event_id, version.version, source_run_id)
                for source_run_id in version.source_run_ids
            ],
        )
        cursor.executemany(
            """INSERT INTO warning_approvals (
                event_id, version, sequence, actor_id, role, decision,
                reason, decided_at
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
            [
                (
                    version.event_id,
                    version.version,
                    index,
                    approval.actor_id,
                    approval.role.value,
                    approval.decision,
                    approval.reason,
                    approval.decided_at,
                )
                for index, approval in enumerate(version.approvals, start=1)
            ],
        )

    @staticmethod
    def _insert_audit_event(
        cursor,
        version: WarningVersion,
        from_status: str | None,
        action: str,
    ) -> None:
        cursor.execute(
            """
            INSERT INTO warning_audit_events (
                event_id, version, action, from_status, to_status,
                actor_id, actor_role, reason, occurred_at, source_run_ids,
                snapshot
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                version.event_id,
                version.version,
                action,
                from_status,
                version.status.value,
                version.created_by,
                version.approvals[-1].role.value if version.approvals else "system",
                version.reason,
                version.created_at,
                list(version.source_run_ids),
                PostgresRepository._jsonb(version.to_document()),
            ),
        )

    def _get_warning_event(self, field: str, value: str) -> WarningEvent | None:
        with self._connect() as connection, connection.cursor() as cursor:
            cursor.execute(
                f"SELECT document FROM warning_events WHERE {field} = %s",  # noqa: S608
                (value,),
            )
            row = cursor.fetchone()
        return WarningEvent.from_document(row["document"]) if row else None

    def get_warning_event(self, event_id: str) -> WarningEvent | None:
        return self._get_warning_event("event_id", event_id)

    def get_warning_by_fingerprint(
        self, fingerprint: str
    ) -> WarningEvent | None:
        return self._get_warning_event("dedupe_fingerprint", fingerprint)

    def get_warning_version(
        self, event_id: str, version: int
    ) -> WarningVersion | None:
        with self._connect() as connection, connection.cursor() as cursor:
            cursor.execute(
                """SELECT document FROM warning_versions
                WHERE event_id = %s AND version = %s""",
                (event_id, version),
            )
            row = cursor.fetchone()
        return WarningVersion.from_document(row["document"]) if row else None

    def list_warning_events(
        self, source_run_ids: set[str] | None = None
    ) -> list[WarningEvent]:
        with self._connect() as connection, connection.cursor() as cursor:
            if source_run_ids is None:
                cursor.execute("SELECT document FROM warning_events ORDER BY event_id")
            else:
                cursor.execute(
                    """
                    SELECT DISTINCT event.event_id, event.document
                    FROM warning_events event
                    JOIN warning_source_runs source ON source.event_id = event.event_id
                    WHERE source.source_run_id = ANY(%s)
                    ORDER BY event.event_id
                    """,
                    (list(source_run_ids),),
                )
            return [
                WarningEvent.from_document(row["document"])
                for row in cursor.fetchall()
            ]

    def save_warning_transition(
        self, event: WarningEvent, version: WarningVersion
    ) -> None:
        try:
            with self._connect() as connection, connection.cursor() as cursor:
                cursor.execute(
                    """SELECT event.active_version, version.status AS prior_status
                    FROM warning_events event
                    JOIN warning_versions version
                        ON version.event_id = event.event_id
                        AND version.version = event.active_version
                    WHERE event.event_id = %s FOR UPDATE OF event""",
                    (event.event_id,),
                )
                current = cursor.fetchone()
                if (
                    current is None
                    or current["active_version"] != version.supersedes_version
                ):
                    raise ValueError("warning event was concurrently modified")
                self._insert_warning_version(cursor, version)
                self._insert_audit_event(
                    cursor,
                    version,
                    current["prior_status"],
                    "status_transition",
                )
                cursor.execute(
                    """
                    UPDATE warning_events SET
                        active_version = %s, current_status = %s,
                        updated_at = %s, document = %s
                    WHERE event_id = %s
                    """,
                    (
                        event.active_version,
                        event.current_status.value,
                        event.updated_at,
                        self._jsonb(event.to_document()),
                        event.event_id,
                    ),
                )
        except psycopg.errors.UniqueViolation as exc:
            raise ValueError("warning version already exists") from exc

    def list_warning_audit_events(self, event_id: str) -> list[dict]:
        with self._connect() as connection, connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT audit_id, event_id, version, action, from_status,
                    to_status, actor_id, actor_role, reason, occurred_at,
                    source_run_ids, snapshot
                FROM warning_audit_events
                WHERE event_id = %s ORDER BY audit_id
                """,
                (event_id,),
            )
            return [dict(row) for row in cursor.fetchall()]

    def publish_warning_to_sandbox(
        self,
        event: WarningEvent,
        version: WarningVersion,
        publication: SandboxPublication,
        message: OutboxMessage,
    ) -> bool:
        try:
            with self._connect() as connection, connection.cursor() as cursor:
                cursor.execute(
                    """SELECT event.active_version, prior.status AS prior_status
                    FROM warning_events event
                    JOIN warning_versions prior
                        ON prior.event_id = event.event_id
                        AND prior.version = event.active_version
                    WHERE event.event_id = %s FOR UPDATE OF event""",
                    (event.event_id,),
                )
                current = cursor.fetchone()
                if (
                    current is None
                    or current["active_version"] != version.supersedes_version
                ):
                    raise ValueError("warning event was concurrently modified")
                self._insert_warning_version(cursor, version)
                self._insert_audit_event(
                    cursor, version, current["prior_status"], "status_transition"
                )
                cursor.execute(
                    """UPDATE warning_events SET active_version = %s,
                        current_status = %s, updated_at = %s, document = %s
                    WHERE event_id = %s""",
                    (
                        event.active_version,
                        event.current_status.value,
                        event.updated_at,
                        self._jsonb(event.to_document()),
                        event.event_id,
                    ),
                )
                cursor.execute(
                    """
                    INSERT INTO sandbox_publications (
                        publication_id, event_id, warning_version, channel,
                        actor_id, published_at, payload
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        publication.publication_id,
                        publication.event_id,
                        publication.warning_version,
                        publication.channel,
                        publication.actor_id,
                        publication.published_at,
                        self._jsonb(publication.payload),
                    ),
                )
                cursor.execute(
                    """
                    INSERT INTO sandbox_delivery_outbox (
                        message_id, publication_id, channel, status,
                        created_at, payload
                    ) VALUES (%s, %s, %s, %s, %s, %s)
                    """,
                    (
                        message.message_id,
                        message.publication_id,
                        message.channel,
                        message.status,
                        message.created_at,
                        self._jsonb(message.payload),
                    ),
                )
            return True
        except psycopg.errors.UniqueViolation:
            return False

    def get_sandbox_publication(
        self, event_id: str, warning_version: int
    ) -> SandboxPublication | None:
        with self._connect() as connection, connection.cursor() as cursor:
            cursor.execute(
                """SELECT publication_id, event_id, warning_version, channel,
                    actor_id, published_at, payload
                FROM sandbox_publications
                WHERE event_id = %s AND warning_version = %s""",
                (event_id, warning_version),
            )
            row = cursor.fetchone()
        return SandboxPublication.from_document(dict(row)) if row else None

    def list_sandbox_outbox(self) -> list[dict]:
        with self._connect() as connection, connection.cursor() as cursor:
            cursor.execute(
                """SELECT message_id, publication_id, channel, status,
                    created_at, payload
                FROM sandbox_delivery_outbox ORDER BY created_at"""
            )
            return [dict(row) for row in cursor.fetchall()]
