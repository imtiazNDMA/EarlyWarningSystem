"""Drafts wait for a reviewer: the queue, transitions and what the public sees."""

import json
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from tests.conftest import (
    ADMIN_TOKEN,
    RECORDED_FORECAST,
    REVIEWER,
    REVIEWER_PASSWORD,
    Model,
    Upstream,
    draft_turn,
)
from tests.test_alerts_api import (
    EXTREME_RAIN,
    KARACHI_CENTRAL_LAT,
    LAHORE_LAT,
    SEVERE_RAIN,
    only_in,
)
from tests.test_analyst import submit
from tests.test_auth import signed_in

ADMIN = {"X-Admin-Token": ADMIN_TOKEN}
REJECTION = {
    "action": "reject",
    "reason_category": "wrong_severity",
    "reason": "Gauges show far less rain.",
}
REVISION = {
    "action": "request_revision",
    "reason_category": "wording",
    "reason": "Name the low-lying areas at risk.",
}


async def cycle(client: AsyncClient, upstream: Upstream, rain: dict[str, Any]) -> None:
    """Run a cycle with the given rain in Lahore, leaving its drafts unreviewed."""
    upstream.payload_for = only_in(LAHORE_LAT, rain)
    response = await client.post("/api/runs", headers=ADMIN)
    assert response.json()["status"] == "succeeded"


async def as_reviewer(client: AsyncClient) -> None:
    response = await client.post(
        "/api/auth/login", json={"username": REVIEWER, "password": REVIEWER_PASSWORD}
    )
    assert response.status_code == 200


async def queue(client: AsyncClient, **params: str) -> list[dict[str, Any]]:
    response = await client.get("/api/review/queue", params=params)
    assert response.status_code == 200
    found: list[dict[str, Any]] = response.json()
    return found


async def decide(
    client: AsyncClient, alert_id: int, body: dict[str, Any]
) -> dict[str, Any]:
    response = await client.post(
        f"/api/review/alerts/{alert_id}/transitions", json=body
    )
    assert response.status_code == 200, response.text
    decided: dict[str, Any] = response.json()
    return decided


async def public(client: AsyncClient) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = (await client.get("/api/alerts")).json()
    return found


class TestDrafts:
    async def test_a_cycle_writes_drafts_the_public_cannot_see(
        self, client: AsyncClient, upstream: Upstream
    ) -> None:
        await cycle(client, upstream, SEVERE_RAIN)

        await as_reviewer(client)
        (draft,) = await queue(client)

        assert draft["status"] == "pending_review"
        assert await public(client) == []
        unknown = await client.get(f"/api/alerts/{draft['id']}")
        assert unknown.status_code == 404

    async def test_the_queue_is_oldest_first(
        self, client: AsyncClient, upstream: Upstream
    ) -> None:
        await cycle(client, upstream, SEVERE_RAIN)
        # Lahore's draft still fits, so only Karachi gets a new one
        upstream.payload_for = lambda lat, _lon: (
            SEVERE_RAIN
            if lat in (LAHORE_LAT, KARACHI_CENTRAL_LAT)
            else RECORDED_FORECAST
        )
        response = await client.post("/api/runs", headers=ADMIN)
        assert response.json()["status"] == "succeeded"

        await as_reviewer(client)
        first, second = await queue(client)

        assert first["id"] < second["id"]
        assert (first["district_id"], second["district_id"]) == (
            "lahore",
            "karachi-central",
        )


class TestApproval:
    async def test_makes_the_draft_the_public_active_alert(
        self, client: AsyncClient, upstream: Upstream
    ) -> None:
        await cycle(client, upstream, SEVERE_RAIN)
        await as_reviewer(client)
        (draft,) = await queue(client)

        decided = await decide(client, draft["id"], {"action": "approve"})

        assert decided["status"] == "active"
        (review,) = decided["reviews"]
        assert review["action"] == "approve"
        me = (await client.get("/api/auth/me")).json()
        assert review["reviewer_id"] == me["id"]
        (shown,) = await public(client)
        assert (shown["id"], shown["status"]) == (draft["id"], "active")

    async def test_a_replacement_waits_and_then_supersedes_the_active_alert(
        self, client: AsyncClient, upstream: Upstream
    ) -> None:
        await cycle(client, upstream, SEVERE_RAIN)
        await as_reviewer(client)
        (severe,) = await queue(client)
        await decide(client, severe["id"], {"action": "approve"})

        await cycle(client, upstream, EXTREME_RAIN)
        (extreme,) = await queue(client)

        # Until a reviewer approves the replacement, the severe alert stands
        assert extreme["supersedes_id"] == severe["id"]
        assert [a["status"] for a in await public(client)] == ["active"]

        await decide(client, extreme["id"], {"action": "approve"})

        newest, oldest = await public(client)
        assert (newest["severity"], newest["status"]) == ("extreme", "active")
        assert (oldest["id"], oldest["status"]) == (severe["id"], "superseded")
        detail = (await client.get(f"/api/alerts/{severe['id']}")).json()
        assert detail["superseded_by_id"] == extreme["id"]


class TestWhatChanged:
    async def test_a_replacement_shows_what_changed_since_the_live_alert(
        self, client: AsyncClient, upstream: Upstream
    ) -> None:
        await cycle(client, upstream, SEVERE_RAIN)
        await as_reviewer(client)
        (severe,) = await queue(client)
        await decide(client, severe["id"], {"action": "approve"})
        await cycle(client, upstream, EXTREME_RAIN)
        (extreme,) = await queue(client)

        detail = (await client.get(f"/api/review/alerts/{extreme['id']}")).json()

        assert detail["changes"] == [
            {"field": "severity", "live": "severe", "draft": "extreme"}
        ]

    async def test_a_first_draft_has_nothing_to_compare(
        self, client: AsyncClient, upstream: Upstream
    ) -> None:
        await cycle(client, upstream, SEVERE_RAIN)
        await as_reviewer(client)
        (draft,) = await queue(client)

        detail = (await client.get(f"/api/review/alerts/{draft['id']}")).json()

        assert detail["changes"] == []


class TestRejection:
    async def test_ends_the_draft_and_records_why(
        self, client: AsyncClient, upstream: Upstream
    ) -> None:
        await cycle(client, upstream, SEVERE_RAIN)
        await as_reviewer(client)
        (draft,) = await queue(client)

        decided = await decide(client, draft["id"], REJECTION)

        assert decided["status"] == "rejected"
        assert decided["ended_at"] is not None
        (review,) = decided["reviews"]
        assert review["reason_category"] == "wrong_severity"
        assert review["reason"] == "Gauges show far less rain."
        assert await queue(client) == []
        assert len(await queue(client, status="rejected")) == 1
        assert await public(client) == []

    @pytest.mark.parametrize("body", [REJECTION, REVISION])
    async def test_needs_a_reason(
        self, client: AsyncClient, upstream: Upstream, body: dict[str, Any]
    ) -> None:
        await cycle(client, upstream, SEVERE_RAIN)
        await as_reviewer(client)
        (draft,) = await queue(client)

        response = await client.post(
            f"/api/review/alerts/{draft['id']}/transitions",
            json={"action": body["action"]},
        )

        assert response.status_code == 422


class TestTransitionsAreValidated:
    @pytest.mark.parametrize("first", [REJECTION, REVISION, {"action": "approve"}])
    @pytest.mark.parametrize("second", [REJECTION, REVISION, {"action": "approve"}])
    async def test_a_decided_draft_cannot_be_decided_again(
        self,
        client: AsyncClient,
        upstream: Upstream,
        first: dict[str, Any],
        second: dict[str, Any],
    ) -> None:
        await cycle(client, upstream, SEVERE_RAIN)
        await as_reviewer(client)
        (draft,) = await queue(client)
        await decide(client, draft["id"], first)

        response = await client.post(
            f"/api/review/alerts/{draft['id']}/transitions", json=second
        )

        assert response.status_code == 409

    async def test_a_superseded_alert_cannot_be_approved(
        self, client: AsyncClient, upstream: Upstream
    ) -> None:
        await cycle(client, upstream, SEVERE_RAIN)
        await as_reviewer(client)
        (severe,) = await queue(client)
        await decide(client, severe["id"], {"action": "approve"})
        await cycle(client, upstream, EXTREME_RAIN)
        (extreme,) = await queue(client)
        await decide(client, extreme["id"], {"action": "approve"})

        response = await client.post(
            f"/api/review/alerts/{severe['id']}/transitions",
            json={"action": "approve"},
        )

        assert response.status_code == 409
        assert "superseded" in response.json()["detail"]

    async def test_an_unknown_alert_is_404(self, client: AsyncClient) -> None:
        await as_reviewer(client)

        response = await client.post(
            "/api/review/alerts/999999/transitions", json={"action": "approve"}
        )

        assert response.status_code == 404


class TestRevisionRequests:
    async def test_the_next_cycle_redrafts_with_the_reviewers_note(
        self, client: AsyncClient, upstream: Upstream, model: Model
    ) -> None:
        model.loaded = True
        model.turns = [submit()]
        model.drafts = [draft_turn()]
        await cycle(client, upstream, SEVERE_RAIN)
        await as_reviewer(client)
        (draft,) = await queue(client)
        await decide(client, draft["id"], REVISION)

        await cycle(client, upstream, SEVERE_RAIN)

        brief = json.loads(model.draft_requests[-1]["messages"][1]["content"])
        assert brief["reviewer_note"] == "wording: Name the low-lying areas at risk."
        (redraft,) = await queue(client)
        assert redraft["id"] != draft["id"]
        # The request is answered, so the next draft, for worse rain, carries no note
        assert await queue(client, status="revision_requested") == []
        model.turns = [submit(severity="extreme")]
        await cycle(client, upstream, EXTREME_RAIN)
        brief = json.loads(model.draft_requests[-1]["messages"][1]["content"])
        assert brief["severity"] == "extreme"
        assert "reviewer_note" not in brief

    async def test_a_first_draft_carries_no_note(
        self, client: AsyncClient, upstream: Upstream, model: Model
    ) -> None:
        model.loaded = True
        model.turns = [submit()]
        model.drafts = [draft_turn()]

        await cycle(client, upstream, SEVERE_RAIN)

        brief = json.loads(model.draft_requests[0]["messages"][1]["content"])
        assert "reviewer_note" not in brief


class TestAccess:
    @pytest.mark.parametrize("path", ["/api/review/queue", "/api/review/alerts/1"])
    async def test_reading_the_queue_needs_the_reviewer_role(
        self, client: AsyncClient, db_session: AsyncSession, path: str
    ) -> None:
        anonymous = await client.get(path)
        await signed_in(client, db_session, "watcher", "viewer")
        viewer = await client.get(path)

        assert anonymous.status_code == 401
        assert viewer.status_code == 403

    async def test_review_records_cannot_be_changed_or_deleted(
        self, client: AsyncClient, upstream: Upstream, db_session: AsyncSession
    ) -> None:
        await cycle(client, upstream, SEVERE_RAIN)
        await as_reviewer(client)
        (draft,) = await queue(client)
        await decide(client, draft["id"], {"action": "approve"})

        for statement in (
            "UPDATE alert_reviews SET action = 'reject'",
            "DELETE FROM alert_reviews",
        ):
            with pytest.raises(DBAPIError, match="append-only"):
                async with db_session.begin_nested():
                    await db_session.execute(text(statement))
