from datetime import UTC, datetime, timedelta

from app import create_app
from domain.forecast import DataQualityReport, DataStatus, ForecastRun, Location
from domain.warning import WarningStatus
from repositories.memory import InMemoryRepository
from services.hazard_workflow_service import HazardWorkflowService

NOW = datetime(2026, 9, 18, 6, tzinfo=UTC)


def _application():
    repository = InMemoryRepository(clock=lambda: NOW)
    workflow = HazardWorkflowService(repository, clock=lambda: NOW)
    run = ForecastRun(
        run_id="run-heat-1",
        provider="open-meteo",
        location=Location(
            "PK:PUNJAB:LAHORE", "PUNJAB", "LAHORE", 31.5204, 74.3587
        ),
        requested_days=1,
        retrieved_at=NOW,
        fresh_until=NOW + timedelta(hours=3),
        usable_until=NOW + timedelta(hours=9),
        payload={
            "daily": {
                "time": ["2026-09-18"],
                "temperature_2m_max": [45.0],
                "temperature_2m_min": [28.0],
            },
            "hourly": {
                "time": ["2026-09-18T12:00"],
                "apparent_temperature": [48.0],
                "relative_humidity_2m": [45.0],
            },
        },
        quality=DataQualityReport(DataStatus.FRESH, 1, 1),
        checksum="heat-checksum",
        source_url="https://api.open-meteo.com/v1/forecast",
    )
    event = workflow.process_forecast(run)[0]
    app = create_app(
        {"TESTING": True},
        services={"hazard_workflow": workflow},
        repository=repository,
    )
    return app.test_client(), repository, event


def _headers(actor_id: str, role: str) -> dict[str, str]:
    return {"X-Actor-Id": actor_id, "X-Actor-Role": role}


def test_review_queue_and_detail_include_evidence_and_audit():
    client, _, event = _application()

    headers = _headers("operator-1", "analyst")
    queue = client.get("/warnings?status=candidate", headers=headers)
    detail = client.get(f"/warnings/{event.event_id}", headers=headers)

    assert queue.status_code == 200
    assert queue.json["warnings"][0]["event_id"] == event.event_id
    assert detail.status_code == 200
    assert detail.json["finding"]["hazard_type"] == "extreme_heat"
    assert detail.json["finding"]["evidence"]
    assert detail.json["audit"][0]["action"] == "candidate_created"


def test_review_evidence_requires_temporary_operator_identity():
    client, _, event = _application()

    queue = client.get("/warnings")
    detail = client.get(f"/warnings/{event.event_id}")

    assert queue.status_code == 400
    assert detail.status_code == 400


def test_transition_requires_explicit_actor_headers():
    client, _, event = _application()

    response = client.post(
        f"/warnings/{event.event_id}/transitions",
        json={"target": "under_review", "reason": "Evidence checked"},
    )

    assert response.status_code == 400
    assert "headers are required" in response.json["message"]


def test_full_review_approval_and_atomic_sandbox_publication():
    client, repository, event = _application()

    review = client.post(
        f"/warnings/{event.event_id}/transitions",
        headers=_headers("analyst-1", "analyst"),
        json={"target": "under_review", "reason": "Evidence checked"},
    )
    approval = client.post(
        f"/warnings/{event.event_id}/transitions",
        headers=_headers("approver-1", "approver"),
        json={"target": "approved", "reason": "Approved for sandbox"},
    )
    publication = client.post(
        f"/warnings/{event.event_id}/publish-sandbox",
        headers=_headers("publisher-1", "publisher"),
        json={"reason": "Publish to operations sandbox"},
    )

    assert review.status_code == 200
    assert approval.status_code == 200
    assert publication.status_code == 200
    assert publication.json["created"] is True
    assert publication.json["version"]["status"] == "published"
    assert publication.json["publication"]["channel"] == (
        "operations-dashboard-sandbox"
    )
    assert repository.get_warning_event(event.event_id).current_status == (
        WarningStatus.PUBLISHED
    )
    assert len(repository.list_sandbox_outbox()) == 1


def test_generic_transition_cannot_bypass_atomic_publication():
    client, repository, event = _application()
    client.post(
        f"/warnings/{event.event_id}/transitions",
        headers=_headers("analyst-1", "analyst"),
        json={"target": "under_review", "reason": "Evidence checked"},
    )
    client.post(
        f"/warnings/{event.event_id}/transitions",
        headers=_headers("approver-1", "approver"),
        json={"target": "approved", "reason": "Approved"},
    )

    response = client.post(
        f"/warnings/{event.event_id}/transitions",
        headers=_headers("publisher-1", "publisher"),
        json={"target": "published", "reason": "Attempt bypass"},
    )

    assert response.status_code == 409
    assert repository.get_warning_event(event.event_id).current_status == (
        WarningStatus.APPROVED
    )
    assert repository.list_sandbox_outbox() == []


def test_sandbox_publication_is_idempotent():
    client, repository, event = _application()
    client.post(
        f"/warnings/{event.event_id}/transitions",
        headers=_headers("analyst-1", "analyst"),
        json={"target": "under_review", "reason": "Evidence checked"},
    )
    client.post(
        f"/warnings/{event.event_id}/transitions",
        headers=_headers("approver-1", "approver"),
        json={"target": "approved", "reason": "Approved"},
    )
    first = client.post(
        f"/warnings/{event.event_id}/publish-sandbox",
        headers=_headers("publisher-1", "publisher"),
        json={"reason": "Publish"},
    )
    second = client.post(
        f"/warnings/{event.event_id}/publish-sandbox",
        headers=_headers("publisher-2", "publisher"),
        json={"reason": "Retry publish"},
    )

    assert first.json["created"] is True
    assert second.status_code == 200
    assert second.json["created"] is False
    assert first.json["publication"]["publication_id"] == (
        second.json["publication"]["publication_id"]
    )
    assert len(repository.list_sandbox_outbox()) == 1


def test_publication_before_approval_is_rejected_without_outbox():
    client, repository, event = _application()

    response = client.post(
        f"/warnings/{event.event_id}/publish-sandbox",
        headers=_headers("publisher-1", "publisher"),
        json={"reason": "Attempt shortcut"},
    )

    assert response.status_code == 409
    assert repository.get_warning_event(event.event_id).current_status == (
        WarningStatus.CANDIDATE
    )
    assert repository.list_sandbox_outbox() == []
