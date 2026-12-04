"""A reviewer's decisions on drafted alerts (ADR 0003).

Only a ``pending_review`` draft can be decided. Approval makes it active and
supersedes whatever was active for its district and hazard; rejection and a
revision request end it. Each decision is an append-only ``alert_reviews`` row.
Approval sends nothing anywhere (ADR 0004).
"""

import datetime as dt
from collections.abc import Sequence
from typing import Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ews.alerts.models import Alert, AlertReview
from ews.auth.models import User

ReviewAction = Literal["approve", "reject", "request_revision"]
ReasonCategory = Literal[
    "wrong_hazard",
    "wrong_severity",
    "wrong_timing",
    "wrong_area",
    "evidence",
    "wording",
    "translation",
    "other",
]

STATUS_AFTER: dict[ReviewAction, str] = {
    "approve": "active",
    "reject": "rejected",
    "request_revision": "revision_requested",
}


class NotAwaitingReviewError(Exception):
    """The alert is not a draft awaiting review, so it cannot be decided."""

    def __init__(self, status: str) -> None:
        super().__init__(f"The alert is {status}, not pending_review.")
        self.status = status


async def decide_draft(
    session: AsyncSession,
    alert: Alert,
    reviewer: User,
    action: ReviewAction,
    reason_category: ReasonCategory | None = None,
    reason: str | None = None,
) -> AlertReview:
    """Record a reviewer's decision on a draft and apply it; the caller commits.

    Raises:
        NotAwaitingReviewError: The alert is not ``pending_review``.
    """
    if alert.status != "pending_review":
        raise NotAwaitingReviewError(alert.status)
    now = dt.datetime.now(dt.UTC)
    if action == "approve":
        # One active alert per district and hazard: the approved one
        for active in await session.scalars(
            select(Alert).where(
                Alert.district_id == alert.district_id,
                Alert.hazard == alert.hazard,
                Alert.status == "active",
            )
        ):
            active.status = "superseded"
            active.ended_at = now
        alert.effective_at = now
    else:
        alert.ended_at = now
    alert.status = STATUS_AFTER[action]
    review = AlertReview(
        alert_id=alert.id,
        reviewer_id=reviewer.id,
        action=action,
        reason_category=reason_category,
        reason=reason,
        at=now,
    )
    session.add(review)
    await session.flush()
    return review


async def reviews_of(session: AsyncSession, alert_id: int) -> Sequence[AlertReview]:
    """Every decision recorded on an alert, oldest first."""
    rows = await session.scalars(
        select(AlertReview)
        .where(AlertReview.alert_id == alert_id)
        .order_by(AlertReview.id)
    )
    return rows.all()


async def open_revision_notes(session: AsyncSession) -> dict[tuple[str, str], str]:
    """What reviewers asked to change, by district and hazard, for drafts they
    sent back that no newer draft has answered yet."""
    rows = await session.execute(
        select(Alert.district_id, Alert.hazard, AlertReview)
        .join(AlertReview, AlertReview.alert_id == Alert.id)
        .where(
            Alert.status == "revision_requested",
            AlertReview.action == "request_revision",
        )
        .order_by(AlertReview.id)
    )
    # The latest request wins where a district and hazard has several
    return {
        (district_id, hazard): f"{review.reason_category}: {review.reason}"
        for district_id, hazard, review in rows
    }
