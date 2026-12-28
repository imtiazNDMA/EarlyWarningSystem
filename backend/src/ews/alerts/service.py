"""Apply the alert lifecycle after a screening, and read alerts back."""

import datetime as dt
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, cast

from sqlalchemy import exists, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ews.alerts.lifecycle import (
    Action,
    ActiveAlert,
    Certainty,
    Urgency,
    certainty,
    decide_with_draft,
    urgency,
)
from ews.alerts.models import Alert, AlertReview
from ews.alerts.text import AlertText, write_alert_text
from ews.alerts.times import window
from ews.districts.models import District
from ews.screening.rules import LEVELS, DailyValue, Level, Signal
from ews.screening.thresholds import thresholds_version

# A superseded alert is ended when a reviewer approves its replacement
ENDED_STATUS = {
    Action.CANCEL: "cancelled",
    Action.EXPIRE: "expired",
}

# What becomes of a draft still awaiting review that no longer fits the signal
PENDING_ENDED_STATUS = {
    Action.SUPERSEDE: "superseded",
    Action.CANCEL: "cancelled",
    Action.EXPIRE: "expired",
}

# An alert the public may see: one a reviewer approved
APPROVED = exists().where(
    AlertReview.alert_id == Alert.id, AlertReview.action == "approve"
)


@dataclass(frozen=True)
class Screened:
    """One district's screening result within a run."""

    district_id: str
    snapshot_id: int
    days: Sequence[DailyValue]
    signals: Sequence[Signal]
    # Hazards successfully assessed by this source, including those with no signal
    assessed_hazards: frozenset[str]
    # Hazard -> urgency and certainty as an analyst judged them; a hazard not
    # listed here gets both from lead time alone
    judgements: Mapping[str, tuple[Urgency, Certainty]] = field(default_factory=dict)
    # When the snapshot behind the screening was fetched
    forecast_issued_at: dt.datetime | None = None
    # Hazards whose data failed a quality check: nothing is read as calm for them
    insufficient: frozenset[str] = frozenset()


def evidence_for(signal: Signal, screened: Screened) -> list[dict[str, Any]]:
    """The forecast values behind a signal, each tied to its snapshot."""
    values = {day.date: getattr(day, signal.metric) for day in screened.days}
    return [
        {
            "snapshot_id": screened.snapshot_id,
            "metric": signal.metric,
            "unit": signal.unit,
            "date": date.isoformat(),
            "value": values[date],
            "threshold": signal.threshold,
        }
        for date in signal.days_over
    ]


@dataclass(frozen=True)
class Planned:
    """What the lifecycle decided for one district and hazard, before it is done."""

    screened: Screened
    hazard: str
    action: Action
    existing: Alert | None
    signal: Signal | None
    # First day of the forecast the decision was made against
    today: dt.date
    # A draft still waiting for review, and what happens to it
    pending: Alert | None = None
    pending_action: Action = Action.NONE
    # Older drafts still waiting for the same district and hazard; retired as
    # duplicates of the newest
    older_drafts: tuple[Alert, ...] = ()

    @property
    def key(self) -> tuple[str, str]:
        return self.screened.district_id, self.hazard

    @property
    def needs_text(self) -> bool:
        """Whether carrying this out writes a new alert."""
        return self.signal is not None and self.action in (
            Action.ISSUE,
            Action.SUPERSEDE,
        )


@dataclass(frozen=True)
class Authored:
    """An alert's wording, who wrote it, and why it is held back if it is."""

    text: AlertText
    # "rules" for templates, "model" for the drafter
    generated_by: str
    # Checks the wording failed; a held alert is stored but never active
    held_reasons: list[str] | None = None
    # The same wording in Urdu; without it the alert is published in English alone
    urdu: AlertText | None = None


async def plan_lifecycle(
    session: AsyncSession, screenings: Sequence[Screened]
) -> list[Planned]:
    """Decide, without changing anything, what each screening means for alerts.

    For each district and hazard: issue an alert for a new signal, leave a
    matching alert alone, supersede one whose severity or window changed, and
    cancel or expire one whose signal has gone.
    """
    current = (
        await session.scalars(
            select(Alert)
            .where(Alert.status.in_(("active", "pending_review")))
            .order_by(Alert.id)
        )
    ).all()
    active_by_key = {
        (a.district_id, a.hazard): a for a in current if a.status == "active"
    }
    # The newest draft awaiting review wins where several are waiting
    waiting: dict[tuple[str, str], list[Alert]] = {}
    for alert in current:
        if alert.status == "pending_review":
            waiting.setdefault((alert.district_id, alert.hazard), []).append(alert)
    pending_by_key = {key: drafts[-1] for key, drafts in waiting.items()}
    plan: list[Planned] = []

    for screened in screenings:
        if not screened.days:
            continue
        # The forecast's own first day, so the decision does not depend on the
        # server's clock or time zone
        today = screened.days[0].date
        signals = {signal.hazard: signal for signal in screened.signals}
        hazards = set(signals) | {
            hazard
            for district_id, hazard in active_by_key.keys() | pending_by_key.keys()
            if district_id == screened.district_id
            and hazard in screened.assessed_hazards
        }

        for hazard in sorted(hazards):
            existing = active_by_key.get((screened.district_id, hazard))
            pending = pending_by_key.get((screened.district_id, hazard))
            signal = signals.get(hazard)
            if hazard in screened.insufficient and not _outweighs(
                signal, existing, pending
            ):
                # Partial data never cancels or weakens an alert; only time ends it
                signal = None
                existing = existing if existing and existing.expires < today else None
                pending = pending if pending and pending.expires < today else None
                if existing is None and pending is None:
                    continue
            decision = decide_with_draft(
                _window(existing), _window(pending), signal, today
            )
            plan.append(
                Planned(
                    screened=screened,
                    hazard=hazard,
                    action=decision.alert,
                    existing=existing,
                    signal=signal,
                    today=today,
                    pending=pending,
                    pending_action=decision.draft,
                    older_drafts=tuple(
                        waiting.get((screened.district_id, hazard), [])[:-1]
                    ),
                )
            )
    return plan


def _outweighs(signal: Signal | None, *alerts: Alert | None) -> bool:
    """Whether the signal is stronger than every alert and ends no sooner."""
    return signal is not None and all(
        LEVELS.index(signal.level) > LEVELS.index(cast("Level", alert.severity))
        and signal.expires >= alert.expires
        for alert in alerts
        if alert is not None
    )


def _window(alert: Alert | None) -> ActiveAlert | None:
    """The parts of an alert the lifecycle decision compares."""
    return ActiveAlert(alert.severity, alert.onset, alert.expires) if alert else None


async def apply_plan(
    session: AsyncSession,
    run_id: int,
    plan: Sequence[Planned],
    authored: Mapping[tuple[str, str], Authored] | None = None,
) -> Counter[Action]:
    """Carry out a lifecycle plan.

    Args:
        session: Session to write with; the caller commits
        run_id: The run the plan belongs to
        plan: Decisions from ``plan_lifecycle``
        authored: Wording by district and hazard for the alerts being written;
            an alert with none gets rule-based wording, in English alone.
            New alerts are drafts awaiting review, or held when their
            wording failed its checks; either way the alert they would
            replace stays active. A draft written for a district and hazard
            closes any revision request open for them.

    Returns:
        How many times each action was taken
    """
    name_rows = await session.execute(select(District.id, District.name_en))
    names = {district_id: name for district_id, name in name_rows}
    now = dt.datetime.now(dt.UTC)
    taken: Counter[Action] = Counter()

    for planned in plan:
        signal, existing = planned.signal, planned.existing
        wording = (authored or {}).get(planned.key) if planned.needs_text else None
        held = wording is not None and wording.held_reasons is not None
        taken[Action.HOLD if held else planned.action] += 1

        if existing and planned.action in ENDED_STATUS and not held:
            existing.status = ENDED_STATUS[planned.action]
            existing.ended_at = now

        # An out-of-date draft leaves the queue; one being replaced waits for
        # the new draft, since a held one replaces nothing
        pending = planned.pending
        withdrawn = PENDING_ENDED_STATUS.get(planned.pending_action)
        replacing = planned.pending_action == Action.SUPERSEDE
        ending = {draft.id: "superseded" for draft in planned.older_drafts}
        if pending and withdrawn and not (replacing and held):
            ending[pending.id] = withdrawn
        for draft_id, status in ending.items():
            # Only while it still waits: a reviewer may have decided it mid-cycle
            await session.execute(
                update(Alert)
                .where(Alert.id == draft_id, Alert.status == "pending_review")
                .values(status=status, ended_at=now)
                .execution_options(synchronize_session=False)
            )

        if signal is None or not planned.needs_text:
            continue
        screened = planned.screened
        if not held:
            for asked in await session.scalars(
                select(Alert).where(
                    Alert.district_id == screened.district_id,
                    Alert.hazard == planned.hazard,
                    Alert.status == "revision_requested",
                )
            ):
                asked.status = "superseded"
        if wording is None:
            wording = Authored(
                write_alert_text(signal, names[screened.district_id]), "rules"
            )
        judged_urgency, judged_certainty = screened.judgements.get(
            planned.hazard,
            (
                urgency(signal.onset, planned.today),
                certainty(signal.onset, planned.today),
            ),
        )
        onset_at, expires_at = window(signal.onset, signal.expires)
        session.add(
            Alert(
                district_id=screened.district_id,
                run_id=run_id,
                hazard=planned.hazard,
                severity=signal.level,
                urgency=judged_urgency,
                certainty=judged_certainty,
                onset=signal.onset,
                expires=signal.expires,
                onset_at=onset_at,
                expires_at=expires_at,
                forecast_issued_at=screened.forecast_issued_at,
                version=existing.version + 1 if existing else 1,
                threshold_version=thresholds_version(),
                headline_en=wording.text.headline,
                body_en=wording.text.body,
                instructions_en=wording.text.instructions,
                headline_ur=wording.urdu.headline if wording.urdu else None,
                body_ur=wording.urdu.body if wording.urdu else None,
                instructions_ur=wording.urdu.instructions if wording.urdu else None,
                generated_by=wording.generated_by,
                evidence=evidence_for(signal, screened),
                status="held" if held else "pending_review",
                held_reasons=wording.held_reasons,
                issued_at=now,
                # A held alert replaces nothing
                supersedes_id=existing.id if existing and not held else None,
            )
        )
    await session.flush()
    return taken


async def apply_lifecycle(
    session: AsyncSession, run_id: int, screenings: Sequence[Screened]
) -> Counter[Action]:
    """Bring alerts into line with a run's screenings, with rule-based wording."""
    return await apply_plan(session, run_id, await plan_lifecycle(session, screenings))


async def list_alerts(
    session: AsyncSession,
    *,
    status: str | None = None,
    province: str | None = None,
    hazard: str | None = None,
    severity: str | None = None,
    district_id: str | None = None,
    issued_since: dt.datetime | None = None,
    issued_until: dt.datetime | None = None,
    approved_only: bool = True,
    oldest_first: bool = False,
    limit: int = 100,
) -> Sequence[tuple[Alert, District]]:
    """Alerts with their districts, narrowed by any filter given.

    Newest first unless ``oldest_first``. With ``approved_only``, the default,
    only alerts a reviewer approved: never a draft.
    """
    order = Alert.issued_at.asc() if oldest_first else Alert.issued_at.desc()
    statement = (
        select(Alert, District)
        .join(District, District.id == Alert.district_id)
        .order_by(order, Alert.id.asc() if oldest_first else Alert.id.desc())
        .limit(limit)
    )
    if approved_only:
        statement = statement.where(APPROVED)
    if status is not None:
        statement = statement.where(Alert.status == status)
    if province is not None:
        statement = statement.where(func.lower(District.province) == province.lower())
    if hazard is not None:
        statement = statement.where(Alert.hazard == hazard)
    if severity is not None:
        statement = statement.where(Alert.severity == severity)
    if district_id is not None:
        statement = statement.where(Alert.district_id == district_id)
    if issued_since is not None:
        statement = statement.where(Alert.issued_at >= issued_since)
    if issued_until is not None:
        statement = statement.where(Alert.issued_at <= issued_until)
    rows = await session.execute(statement)
    return [(alert, district) for alert, district in rows]


async def get_alert(
    session: AsyncSession, alert_id: int, *, approved_only: bool = True
) -> tuple[Alert, District, int | None] | None:
    """One alert, its district, and the id of the alert that replaced it.

    With ``approved_only``, the default, a draft is treated as unknown.
    """
    statement = (
        select(Alert, District)
        .join(District, District.id == Alert.district_id)
        .where(Alert.id == alert_id)
    )
    if approved_only:
        statement = statement.where(APPROVED)
    row = (await session.execute(statement)).first()
    if row is None:
        return None
    alert, district = row
    superseded_by = await session.scalar(
        select(Alert.id).where(Alert.supersedes_id == alert_id)
    )
    return alert, district, superseded_by
