import os
import subprocess  # noqa: S404
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pandas as pd
import psycopg
import pytest

from domain.forecast import DataQualityReport, DataStatus, ForecastRun, Location
from domain.hazard import (
    Certainty,
    DataSufficiency,
    Evidence,
    HazardFinding,
    HazardType,
    Severity,
    Urgency,
)
from domain.warning import ActorRole, WarningEvent, WarningStatus, WarningVersion
from repositories.postgres import PostgresRepository
from services.hazard_workflow_service import HazardWorkflowService

DATABASE = "early_warnings_repository_test"
DATABASE_URL = f"postgresql://early_warnings:early_warnings_dev@127.0.0.1:5433/{DATABASE}"
NOW = datetime(2026, 9, 22, 6, tzinfo=UTC)
LOCATION = Location("PK-PB-LHE", "PUNJAB", "LAHORE", 31.5204, 74.3587)


def _docker_psql(database: str, sql: str) -> None:  # noqa: S607
    command = [
            "docker",
            "compose",
            "exec",
            "-T",
            "postgis",
            "psql",
            "-v",
            "ON_ERROR_STOP=1",
            "-U",
            "early_warnings",
            "-d",
            database,
            "-c",
            sql,
        ]
    subprocess.run(  # noqa: S603, S607
        command,
        check=True,
        capture_output=True,
        text=True,
    )


@pytest.fixture(scope="module")
def repository():  # noqa: S607
    if os.getenv("RUN_POSTGRES_TESTS") != "1":
        pytest.skip("set RUN_POSTGRES_TESTS=1 to run PostGIS integration tests")
    _docker_psql("postgres", f"DROP DATABASE IF EXISTS {DATABASE}")
    _docker_psql("postgres", f"CREATE DATABASE {DATABASE}")
    command = [
            "powershell",
            "-NoProfile",
            "-File",
            "scripts/migrate_postgres.ps1",
            "-Command",
            "up",
            "-Database",
            DATABASE,
        ]
    subprocess.run(  # noqa: S603, S607
        command,
        check=True,
    )
    instance = PostgresRepository(DATABASE_URL, cache_time=60)
    instance.initialize()
    yield instance
    _docker_psql("postgres", f"DROP DATABASE IF EXISTS {DATABASE}")


def _run(checksum: str = "checksum-1") -> ForecastRun:
    return ForecastRun(
        run_id=f"run-{checksum}",
        provider="open-meteo",
        location=LOCATION,
        requested_days=3,
        retrieved_at=NOW,
        fresh_until=NOW + timedelta(hours=3),
        usable_until=NOW + timedelta(hours=9),
        payload={"daily": {"time": ["2026-09-22"]}},
        quality=DataQualityReport(DataStatus.FRESH, 3, 3),
        checksum=checksum,
        source_url="https://example.test/forecast",
    )


def _finding() -> HazardFinding:
    return HazardFinding(
        finding_id="finding-1",
        hazard_type=HazardType.HEAVY_RAIN,
        severity=Severity.SEVERE,
        certainty=Certainty.HIGH,
        urgency=Urgency.IMMEDIATE,
        location=LOCATION,
        onset=NOW,
        expiry=NOW + timedelta(hours=12),
        lead_time_hours=0,
        evidence=(
            Evidence("precipitation", 35, "mm", NOW.isoformat(), "run-1", 20, True),
        ),
        rule_version="rain-1.0.0",
        data_sufficiency=DataSufficiency.SUFFICIENT,
        fingerprint="fingerprint-1",
        created_at=NOW,
    )


def test_cache_alert_and_purge_contract(repository):
    frame = pd.DataFrame({"Date": ["2026-09-22"], "Max Temp (°C)": [35.0]})
    repository.set_weather_cache("forecast_PUNJAB_LAHORE_3", frame)
    repository.set_raw_weather_cache("weather_3_PUNJAB_LAHORE", {"daily": {}})
    repository.save_alert("PUNJAB", "LAHORE", 3, "warning")

    pd.testing.assert_frame_equal(
        repository.get_weather_cache("forecast_PUNJAB_LAHORE_3"), frame
    )
    assert repository.get_raw_weather_cache_batch(
        ["weather_3_PUNJAB_LAHORE"]
    )["weather_3_PUNJAB_LAHORE"][0] == {"daily": {}}
    assert repository.get_all_alerts(3)["PUNJAB"]["LAHORE"] == "warning"
    assert repository.get_alerts_batch(
        [("PUNJAB", "LAHORE", 3), ("PUNJAB", "MULTAN", 3)]
    ) == {("PUNJAB", "LAHORE", 3): "warning"}
    assert repository.purge_cache("PUNJAB", ["LAHORE"], 3) == 3


def test_forecast_deduplication_and_latest_round_trip(repository):
    run = _run()
    assert repository.save_forecast_run(run) is True
    refreshed = replace(
        run,
        run_id="different-run-id",
        retrieved_at=NOW + timedelta(minutes=5),
        fresh_until=NOW + timedelta(hours=4),
    )
    assert repository.save_forecast_run(refreshed) is False

    stored = repository.get_latest_forecast_run(LOCATION.location_id, 3)
    assert stored.run_id == run.run_id
    assert stored.retrieved_at == refreshed.retrieved_at
    assert stored.location == LOCATION


def test_refresh_lease_is_exclusive_and_releasable(repository):
    assert repository.acquire_refresh_lease(LOCATION.location_id, 3) is True
    assert repository.acquire_refresh_lease(LOCATION.location_id, 3) is False
    repository.release_refresh_lease(LOCATION.location_id, 3)
    assert repository.acquire_refresh_lease(LOCATION.location_id, 3) is True
    repository.release_refresh_lease(LOCATION.location_id, 3)


def test_hazard_and_warning_lifecycle_round_trip(repository):
    run = _run(checksum="warning-source")
    assert repository.save_forecast_run(run) is True
    finding = _finding()
    assert repository.save_hazard_finding(finding) is True
    assert repository.save_hazard_finding(finding) is False
    assert repository.get_hazard_finding(finding.fingerprint) == finding

    version = WarningVersion.candidate("warning-1", finding, run.run_id, NOW)
    event = WarningEvent(
        "warning-1",
        finding.fingerprint,
        1,
        WarningStatus.CANDIDATE,
        NOW,
        NOW,
    )
    assert repository.create_warning(event, version) is True
    assert repository.create_warning(event, version) is False
    assert repository.get_warning_by_fingerprint(finding.fingerprint) == event
    assert repository.list_warning_events({run.run_id}) == [event]

    next_version = replace(
        version,
        version=2,
        status=WarningStatus.UNDER_REVIEW,
        supersedes_version=1,
    )
    next_event = replace(
        event,
        active_version=2,
        current_status=WarningStatus.UNDER_REVIEW,
    )
    repository.save_warning_transition(next_event, next_version)
    assert repository.get_warning_version("warning-1", 1) == version
    assert repository.get_warning_version("warning-1", 2) == next_version

    audit = repository.list_warning_audit_events("warning-1")
    assert [item["action"] for item in audit] == [
        "candidate_created",
        "status_transition",
    ]
    assert audit[1]["from_status"] == WarningStatus.CANDIDATE.value
    assert audit[1]["to_status"] == WarningStatus.UNDER_REVIEW.value
    assert audit[1]["source_run_ids"] == [run.run_id]

    with repository._connect() as connection, connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT hazard_type, severity, certainty, urgency, location_id,
                created_by, supersedes_version
            FROM warning_versions WHERE event_id = %s AND version = 2
            """,
            (event.event_id,),
        )
        normalized = cursor.fetchone()
        cursor.execute(
            """SELECT source_run_id FROM warning_source_runs
            WHERE event_id = %s AND version = 2""",
            (event.event_id,),
        )
        source = cursor.fetchone()
    assert normalized == {
        "hazard_type": finding.hazard_type.value,
        "severity": finding.severity.value,
        "certainty": finding.certainty.value,
        "urgency": finding.urgency.value,
        "location_id": finding.location.location_id,
        "created_by": next_version.created_by,
        "supersedes_version": 1,
    }
    assert source["source_run_id"] == run.run_id

    with pytest.raises(psycopg.errors.RaiseException, match="append-only"):
        with repository._connect() as connection, connection.cursor() as cursor:
            cursor.execute(
                """UPDATE warning_versions SET status = 'failed'
                WHERE event_id = %s AND version = 1""",
                (event.event_id,),
            )

    with pytest.raises(psycopg.errors.RaiseException, match="append-only"):
        with repository._connect() as connection, connection.cursor() as cursor:
            cursor.execute(
                "DELETE FROM warning_audit_events WHERE event_id = %s",
                (event.event_id,),
            )

    with pytest.raises(ValueError, match="concurrently modified"):
        repository.save_warning_transition(next_event, next_version)


def test_atomic_sandbox_publication_round_trip(repository):
    run = _run(checksum="sandbox-publication")
    repository.save_forecast_run(run)
    finding = replace(
        _finding(),
        finding_id="finding-sandbox",
        fingerprint="fingerprint-sandbox",
    )
    repository.save_hazard_finding(finding)
    version = WarningVersion.candidate("warning-sandbox", finding, run.run_id, NOW)
    event = WarningEvent(
        "warning-sandbox",
        finding.fingerprint,
        1,
        WarningStatus.CANDIDATE,
        NOW,
        NOW,
    )
    repository.create_warning(event, version)
    workflow = HazardWorkflowService(repository, clock=lambda: NOW)
    workflow.transition(
        event.event_id,
        WarningStatus.UNDER_REVIEW,
        "analyst-sandbox",
        ActorRole.ANALYST,
        "Evidence checked",
    )
    workflow.transition(
        event.event_id,
        WarningStatus.APPROVED,
        "approver-sandbox",
        ActorRole.APPROVER,
        "Approved",
    )

    published, publication, created = workflow.publish_to_sandbox(
        event.event_id,
        "publisher-sandbox",
        ActorRole.PUBLISHER,
        "Publish to sandbox",
    )

    assert created is True
    assert published.status == WarningStatus.PUBLISHED
    assert repository.get_sandbox_publication(
        event.event_id, published.version
    ) == publication
    assert repository.list_sandbox_outbox()[0]["status"] == "pending"
