from datetime import UTC, datetime
from unittest.mock import MagicMock

from domain.forecast import Location
from domain.hazard import (
    Certainty,
    DataSufficiency,
    Evidence,
    HazardFinding,
    HazardType,
    Severity,
    Urgency,
)
from domain.warning import WarningEvent, WarningStatus, WarningVersion
from repositories.mongo import MongoRepository

NOW = datetime(2026, 9, 18, 6, tzinfo=UTC)
LAHORE = Location("PK-PB-LHE", "PUNJAB", "LAHORE", 31.5204, 74.3587)


def _finding() -> HazardFinding:
    return HazardFinding(
        finding_id="haz-1",
        hazard_type=HazardType.EXTREME_HEAT,
        severity=Severity.WARNING,
        certainty=Certainty.HIGH,
        urgency=Urgency.IMMEDIATE,
        location=LAHORE,
        onset=NOW,
        expiry=NOW,
        lead_time_hours=0.0,
        evidence=(
            Evidence(
                field="temperature_2m_max",
                value=45.0,
                unit="degC",
                timestamp="2026-09-18",
                source="open-meteo",
                threshold=43.0,
                exceeded=True,
            ),
        ),
        rule_version="1.0.0",
        data_sufficiency=DataSufficiency.SUFFICIENT,
        fingerprint="finding-fingerprint",
        created_at=NOW,
    )


def _repository() -> MongoRepository:
    repository = object.__new__(MongoRepository)
    repository.hazard_findings = MagicMock()
    repository.warning_events = MagicMock()
    repository.warning_versions = MagicMock()
    repository.warning_audit_events = MagicMock()
    return repository


def test_mongo_hazard_finding_roundtrip():
    repository = _repository()
    finding = _finding()
    repository.hazard_findings.find_one.return_value = finding.to_document()

    assert repository.save_hazard_finding(finding) is True
    restored = repository.get_hazard_finding(finding.fingerprint)

    assert restored == finding
    repository.hazard_findings.insert_one.assert_called_once()


def test_mongo_warning_event_and_version_roundtrip():
    repository = _repository()
    finding = _finding()
    version = WarningVersion.candidate(
        "warning-1", finding, "run-1", NOW
    )
    event = WarningEvent(
        event_id="warning-1",
        dedupe_fingerprint=finding.fingerprint,
        active_version=1,
        current_status=WarningStatus.CANDIDATE,
        created_at=NOW,
        updated_at=NOW,
    )
    repository.warning_events.find_one.return_value = event.to_document()
    repository.warning_versions.find_one.return_value = version.to_document()

    assert repository.create_warning(event, version) is True
    assert repository.get_warning_event(event.event_id) == event
    assert repository.get_warning_version(event.event_id, 1) == version


def test_warning_models_accept_iso_datetime_documents():
    finding = _finding()
    version = WarningVersion.candidate("warning-1", finding, "run-1", NOW)
    document = version.to_document()
    for field in ("onset", "expiry", "created_at"):
        document[field] = document[field].isoformat()

    restored = WarningVersion.from_document(document)

    assert restored == version
