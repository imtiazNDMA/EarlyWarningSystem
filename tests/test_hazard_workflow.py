from datetime import UTC, datetime, timedelta

import pytest

from domain.forecast import DataQualityReport, DataStatus, ForecastRun, Location
from domain.warning import ActorRole, InvalidWarningTransitionError, WarningStatus
from repositories.memory import InMemoryRepository
from services.hazard_workflow_service import HazardWorkflowService

NOW = datetime(2026, 9, 18, 6, tzinfo=UTC)
LAHORE = Location("PK-PB-LHE", "PUNJAB", "LAHORE", 31.5204, 74.3587)


def _heat_run() -> ForecastRun:
    return ForecastRun(
        run_id="run-heat-1",
        provider="open-meteo",
        location=LAHORE,
        requested_days=2,
        retrieved_at=NOW,
        fresh_until=NOW + timedelta(hours=3),
        usable_until=NOW + timedelta(hours=9),
        payload={
            "daily": {
                "time": ["2026-09-18", "2026-09-19"],
                "temperature_2m_max": [45.0, 30.0],
                "temperature_2m_min": [25.0, 20.0],
            },
            "hourly": {
                "time": ["2026-09-18T12:00", "2026-09-19T12:00"],
                "apparent_temperature": [47.0, 31.0],
                "relative_humidity_2m": [45.0, 40.0],
            },
        },
        quality=DataQualityReport(DataStatus.FRESH, 2, 2),
        checksum="heat-checksum",
        source_url="https://api.open-meteo.com/v1/forecast",
    )


@pytest.fixture
def workflow():
    repository = InMemoryRepository(clock=lambda: NOW)
    service = HazardWorkflowService(repository, clock=lambda: NOW)
    return service, repository


def test_process_forecast_persists_finding_and_candidate(workflow):
    service, repository = workflow

    events = service.process_forecast(_heat_run())

    assert len(events) == 1
    event = events[0]
    assert event.current_status == WarningStatus.CANDIDATE
    version = repository.get_warning_version(event.event_id, 1)
    assert version is not None
    assert version.status == WarningStatus.CANDIDATE
    assert repository.get_hazard_finding(version.finding_fingerprint) is not None


def test_replay_does_not_duplicate_finding_or_warning(workflow):
    service, repository = workflow

    first = service.process_forecast(_heat_run())
    second = service.process_forecast(_heat_run())

    assert first[0].event_id == second[0].event_id
    assert len(repository.hazard_findings) == 1
    assert len(repository.warning_events) == 1
    assert len(repository.warning_versions) == 1


def test_valid_lifecycle_creates_immutable_versions(workflow):
    service, repository = workflow
    event = service.process_forecast(_heat_run())[0]

    review = service.transition(
        event.event_id,
        WarningStatus.UNDER_REVIEW,
        "analyst-1",
        ActorRole.ANALYST,
        "Evidence checked",
    )
    approved = service.transition(
        event.event_id,
        WarningStatus.APPROVED,
        "approver-1",
        ActorRole.APPROVER,
        "Approved for publication",
    )
    published = service.transition(
        event.event_id,
        WarningStatus.PUBLISHED,
        "publisher-1",
        ActorRole.PUBLISHER,
        "Published to operations feed",
    )

    assert [review.version, approved.version, published.version] == [2, 3, 4]
    assert repository.get_warning_version(event.event_id, 1).status == (
        WarningStatus.CANDIDATE
    )
    assert repository.get_warning_version(event.event_id, 2).status == (
        WarningStatus.UNDER_REVIEW
    )
    current = repository.get_warning_event(event.event_id)
    assert current.active_version == 4
    assert current.current_status == WarningStatus.PUBLISHED
    audit = repository.list_warning_audit_events(event.event_id)
    assert [item["to_status"] for item in audit] == [
        WarningStatus.CANDIDATE.value,
        WarningStatus.UNDER_REVIEW.value,
        WarningStatus.APPROVED.value,
        WarningStatus.PUBLISHED.value,
    ]
    assert [item["from_status"] for item in audit] == [
        None,
        WarningStatus.CANDIDATE.value,
        WarningStatus.UNDER_REVIEW.value,
        WarningStatus.APPROVED.value,
    ]


def test_invalid_transition_is_rejected(workflow):
    service, _ = workflow
    event = service.process_forecast(_heat_run())[0]

    with pytest.raises(InvalidWarningTransitionError, match="cannot transition"):
        service.transition(
            event.event_id,
            WarningStatus.PUBLISHED,
            "publisher-1",
            ActorRole.PUBLISHER,
            "Attempted shortcut",
        )


def test_wrong_role_is_rejected(workflow):
    service, _ = workflow
    event = service.process_forecast(_heat_run())[0]

    with pytest.raises(InvalidWarningTransitionError, match="role publisher"):
        service.transition(
            event.event_id,
            WarningStatus.UNDER_REVIEW,
            "publisher-1",
            ActorRole.PUBLISHER,
            "Wrong role",
        )


def test_reason_is_required(workflow):
    service, _ = workflow
    event = service.process_forecast(_heat_run())[0]

    with pytest.raises(InvalidWarningTransitionError, match="reason is required"):
        service.transition(
            event.event_id,
            WarningStatus.UNDER_REVIEW,
            "analyst-1",
            ActorRole.ANALYST,
            " ",
        )


def test_approver_must_be_separate_actor(workflow):
    service, _ = workflow
    event = service.process_forecast(_heat_run())[0]
    service.transition(
        event.event_id,
        WarningStatus.UNDER_REVIEW,
        "person-1",
        ActorRole.ANALYST,
        "Reviewed",
    )

    with pytest.raises(InvalidWarningTransitionError, match="separate"):
        service.transition(
            event.event_id,
            WarningStatus.APPROVED,
            "person-1",
            ActorRole.APPROVER,
            "Self approval",
        )


def test_rejected_warning_is_terminal(workflow):
    service, _ = workflow
    event = service.process_forecast(_heat_run())[0]
    service.transition(
        event.event_id,
        WarningStatus.REJECTED,
        "analyst-1",
        ActorRole.ANALYST,
        "Evidence does not support issuance",
    )

    with pytest.raises(InvalidWarningTransitionError, match="cannot transition"):
        service.transition(
            event.event_id,
            WarningStatus.UNDER_REVIEW,
            "analyst-2",
            ActorRole.ANALYST,
            "Reopen",
        )


def test_atomic_sandbox_publication_creates_one_outbox_message(workflow):
    service, repository = workflow
    event = service.process_forecast(_heat_run())[0]
    service.transition(
        event.event_id,
        WarningStatus.UNDER_REVIEW,
        "analyst-1",
        ActorRole.ANALYST,
        "Evidence checked",
    )
    service.transition(
        event.event_id,
        WarningStatus.APPROVED,
        "approver-1",
        ActorRole.APPROVER,
        "Approved for sandbox publication",
    )

    version, publication, created = service.publish_to_sandbox(
        event.event_id,
        "publisher-1",
        ActorRole.PUBLISHER,
        "Publish to operations sandbox",
    )
    replay_version, replay_publication, replay_created = service.publish_to_sandbox(
        event.event_id, "publisher-2", ActorRole.PUBLISHER, "Retry publication"
    )

    assert version.status == WarningStatus.PUBLISHED
    assert created is True
    assert replay_created is False
    assert replay_version == version
    assert replay_publication == publication
    assert len(repository.list_sandbox_outbox()) == 1
