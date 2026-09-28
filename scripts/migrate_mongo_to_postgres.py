"""Idempotently migrate retained MongoDB records into PostgreSQL/PostGIS."""

import argparse
import hashlib
import json
import os
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dotenv import load_dotenv
from pymongo import MongoClient

from domain.forecast import ForecastRun
from domain.hazard import HazardFinding
from domain.warning import WarningEvent, WarningVersion
from repositories.postgres import PostgresRepository

COLLECTIONS = (
    "weather_cache",
    "alerts",
    "forecast_runs",
    "hazard_findings",
    "warning_events",
    "warning_versions",
)
REPORT_VERSION = 1


def _without_id(document: dict) -> dict:
    return {key: value for key, value in document.items() if key != "_id"}


def _migrate_cache(database, target, counts: Counter) -> None:
    for document in database["weather_cache"].find({}):
        target.import_weather_cache(
            str(document["_id"]),
            document["payload"],
            document["kind"],
            document["created_at"],
            document["expires_at"],
        )
        counts["weather_cache"] += 1
    for document in database["alerts"].find({}):
        target.import_alert(
            document["province"],
            document["district"],
            document["forecast_days"],
            document["alert_text"],
            document["created_at"],
            document["expires_at"],
        )
        counts["alerts"] += 1


def _migrate_forecasts(database, target, counts: Counter) -> None:
    for document in database["forecast_runs"].find({}):
        target.save_forecast_run(ForecastRun.from_document(_without_id(document)))
        counts["forecast_runs"] += 1
    for document in database["hazard_findings"].find({}):
        target.save_hazard_finding(
            HazardFinding.from_document(_without_id(document))
        )
        counts["hazard_findings"] += 1


def _migrate_warnings(database, target, counts: Counter) -> None:
    versions = {
        (document["event_id"], document["version"]): WarningVersion.from_document(
            _without_id(document)
        )
        for document in database["warning_versions"].find({})
    }
    for document in database["warning_events"].find({}):
        event = WarningEvent.from_document(_without_id(document))
        ordered = sorted(
            (version for key, version in versions.items() if key[0] == event.event_id),
            key=lambda version: version.version,
        )
        if not ordered:
            raise ValueError(f"warning event {event.event_id} has no versions")
        initial_event = WarningEvent(
            event.event_id,
            event.dedupe_fingerprint,
            1,
            ordered[0].status,
            event.created_at,
            ordered[0].created_at,
            event.schema_version,
        )
        if target.create_warning(initial_event, ordered[0]):
            counts["warning_events"] += 1
            counts["warning_versions"] += 1
        for version in ordered[1:]:
            if target.get_warning_version(event.event_id, version.version) is not None:
                continue
            current_event = WarningEvent(
                event.event_id,
                event.dedupe_fingerprint,
                version.version,
                version.status,
                event.created_at,
                version.created_at,
                event.schema_version,
            )
            target.save_warning_transition(current_event, version)
            counts["warning_versions"] += 1


def _source_manifest(database) -> dict[str, list[str]]:
    return {
        "weather_cache": sorted(
            str(row["_id"]) for row in database.weather_cache.find({})
        ),
        "alerts": sorted(
            f"{row['province']}|{row['district']}|{row['forecast_days']}"
            for row in database.alerts.find({})
        ),
        "forecast_runs": sorted(
            f"{row['run_id']}|{row['checksum']}"
            for row in database.forecast_runs.find({})
        ),
        "hazard_findings": sorted(
            row["fingerprint"] for row in database.hazard_findings.find({})
        ),
        "warning_events": sorted(
            row["event_id"] for row in database.warning_events.find({})
        ),
        "warning_versions": sorted(
            f"{row['event_id']}|{row['version']}"
            for row in database.warning_versions.find({})
        ),
    }


def _target_manifest(target: PostgresRepository) -> dict[str, list[str]]:
    queries = {
        "weather_cache": "SELECT cache_key AS value FROM weather_cache ORDER BY value",
        "alerts": """SELECT province || '|' || district || '|' || forecast_days
            AS value FROM alerts ORDER BY value""",
        "forecast_runs": """SELECT run_id || '|' || checksum AS value
            FROM forecast_runs ORDER BY value""",
        "hazard_findings": """SELECT fingerprint AS value
            FROM hazard_findings ORDER BY value""",
        "warning_events": """SELECT event_id AS value
            FROM warning_events ORDER BY value""",
        "warning_versions": """SELECT event_id || '|' || version AS value
            FROM warning_versions ORDER BY value""",
    }
    with target._connect() as connection, connection.cursor() as cursor:
        manifest = {}
        for name, query in queries.items():
            cursor.execute(query)
            manifest[name] = [row["value"] for row in cursor.fetchall()]
        return manifest


def _digest(values: list[str]) -> str:
    return hashlib.sha256("\n".join(values).encode()).hexdigest()


def reconcile(
    source: dict, target: dict, allow_target_additions: bool = False
) -> dict:
    """Build deterministic reconciliation evidence and identify divergence."""
    collections = {}
    all_match = True
    for name in COLLECTIONS:
        source_values = source.get(name, [])
        target_values = target.get(name, [])
        missing = sorted(set(source_values) - set(target_values))
        unexpected = sorted(set(target_values) - set(source_values))
        matches = not missing and (allow_target_additions or not unexpected)
        all_match = all_match and matches
        collections[name] = {
            "source_count": len(source_values),
            "target_count": len(target_values),
            "source_digest": _digest(source_values),
            "target_digest": _digest(target_values),
            "missing": missing,
            "unexpected": unexpected,
            "matches": matches,
        }
    return {
        "report_version": REPORT_VERSION,
        "matches": all_match,
        "allow_target_additions": allow_target_additions,
        "collections": collections,
    }


def migrate(
    dry_run: bool = False, allow_target_additions: bool = False
) -> tuple[dict[str, int], dict]:
    """Copy supported collections without deleting or changing MongoDB records."""
    load_dotenv(override=True)
    client = MongoClient(
        os.getenv("MONGODB_URI", "mongodb://127.0.0.1:27017"),
        serverSelectionTimeoutMS=int(os.getenv("MONGODB_TIMEOUT_MS", "5000")),
        tz_aware=True,
    )
    database = client[os.getenv("MONGODB_DATABASE", "early_warnings")]
    target = PostgresRepository(
        os.environ["DATABASE_URL"],
        cache_time=int(os.getenv("CACHE_TIME", "43200")),
        connect_timeout=int(os.getenv("DATABASE_CONNECT_TIMEOUT", "5")),
    )
    print(f"Target PostgreSQL: {os.environ['DATABASE_URL'].rsplit('@', 1)[-1]}")
    target.initialize()
    counts: Counter[str] = Counter()

    source = _source_manifest(database)
    if dry_run:
        report = reconcile(source, _target_manifest(target), allow_target_additions)
        client.close()
        return ({name: len(source[name]) for name in COLLECTIONS}, report)

    _migrate_cache(database, target, counts)
    _migrate_forecasts(database, target, counts)
    _migrate_warnings(database, target, counts)

    report = reconcile(source, _target_manifest(target), allow_target_additions)
    client.close()
    return dict(counts), report


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--report", type=Path)
    parser.add_argument("--allow-target-additions", action="store_true")
    args = parser.parse_args()
    counts, report = migrate(args.dry_run, args.allow_target_additions)
    print("Migration counts:")
    for name in COLLECTIONS:
        print(f"  {name}: {counts.get(name, 0)}")
    print(f"Reconciliation: {'MATCH' if report['matches'] else 'MISMATCH'}")
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(
            json.dumps(report, indent=2, sort_keys=True), encoding="utf-8"
        )
        print(f"Report: {args.report}")
    if not report["matches"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
