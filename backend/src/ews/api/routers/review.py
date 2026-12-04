"""The review queue: drafts a reviewer approves, rejects or sends back.

Every route needs the reviewer role. Approval makes a draft the active alert
and sends nothing anywhere (ADR 0003, ADR 0004).
"""

import datetime as dt
from typing import Annotated, Literal, Self

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field, model_validator

from ews.alerts.models import Alert
from ews.alerts.review import (
    NotAwaitingReviewError,
    ReasonCategory,
    ReviewAction,
    decide_draft,
    reviews_of,
)
from ews.alerts.service import get_alert, list_alerts
from ews.api.dependencies import SessionDep, require_role
from ews.api.routers.alerts import AlertDetail, AlertOut
from ews.auth.models import User

router = APIRouter(prefix="/review", tags=["review"])

ReviewerDep = Annotated[User, Depends(require_role("reviewer"))]

DraftStatus = Literal["pending_review", "revision_requested", "rejected", "held"]


class Transition(BaseModel):
    """A reviewer's decision on a draft.

    Rejecting or sending back needs a reason category and a reason.
    """

    action: ReviewAction
    reason_category: ReasonCategory | None = None
    reason: str | None = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def needs_a_reason(self) -> Self:
        if self.action != "approve" and not (
            self.reason_category and (self.reason or "").strip()
        ):
            raise ValueError("Rejecting or requesting a revision needs a reason.")
        return self


class ReviewOut(BaseModel):
    """One recorded decision."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    reviewer_id: int
    action: ReviewAction
    reason_category: ReasonCategory | None
    reason: str | None
    at: dt.datetime


class Change(BaseModel):
    """One way a draft differs from the live alert it would replace."""

    field: Literal["severity", "onset", "expires"]
    live: str
    draft: str


class DraftDetail(AlertDetail):
    """An alert, any alert, with every review decision taken on it."""

    reviews: list[ReviewOut]
    # How it differs from the alert it would replace; empty when it replaces none
    changes: list[Change]


def _changes(live: Alert | None, draft: Alert) -> list[Change]:
    if live is None:
        return []
    return [
        Change(
            field=name, live=str(getattr(live, name)), draft=str(getattr(draft, name))
        )
        for name in ("severity", "onset", "expires")
        if getattr(live, name) != getattr(draft, name)
    ]


@router.get("/queue")
async def queue(
    session: SessionDep,
    _reviewer: ReviewerDep,
    status: Annotated[DraftStatus, Query()] = "pending_review",
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> list[AlertOut]:
    """Drafts in one state, oldest first: by default those awaiting review."""
    rows = await list_alerts(
        session, status=status, approved_only=False, oldest_first=True, limit=limit
    )
    return [
        AlertOut.model_validate(AlertOut.fields_from(alert, district))
        for alert, district in rows
    ]


async def _detail(session: SessionDep, alert_id: int) -> DraftDetail:
    found = await get_alert(session, alert_id, approved_only=False)
    if found is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown alert: {alert_id}")
    alert, district, superseded_by_id = found
    return DraftDetail.model_validate(
        {
            **AlertOut.fields_from(alert, district),
            "superseded_by_id": superseded_by_id,
            "changes": _changes(
                await session.get(Alert, alert.supersedes_id)
                if alert.supersedes_id
                else None,
                alert,
            ),
            "reviews": [
                ReviewOut.model_validate(r) for r in await reviews_of(session, alert.id)
            ],
        }
    )


@router.get(
    "/alerts/{alert_id}",
    responses={status.HTTP_404_NOT_FOUND: {"description": "Unknown alert"}},
)
async def draft_detail(
    alert_id: int, session: SessionDep, _reviewer: ReviewerDep
) -> DraftDetail:
    """Any alert, draft or not, with its review history."""
    return await _detail(session, alert_id)


@router.post(
    "/alerts/{alert_id}/transitions",
    responses={
        status.HTTP_404_NOT_FOUND: {"description": "Unknown alert"},
        status.HTTP_409_CONFLICT: {"description": "Not awaiting review"},
    },
)
async def transition(
    alert_id: int, body: Transition, session: SessionDep, reviewer: ReviewerDep
) -> DraftDetail:
    """Approve, reject or send back a draft awaiting review."""
    found = await get_alert(session, alert_id, approved_only=False)
    if found is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown alert: {alert_id}")
    try:
        await decide_draft(
            session,
            found[0],
            reviewer,
            body.action,
            body.reason_category,
            body.reason,
        )
    except NotAwaitingReviewError as error:
        raise HTTPException(status.HTTP_409_CONFLICT, str(error)) from error
    await session.commit()
    return await _detail(session, alert_id)
