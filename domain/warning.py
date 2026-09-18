"""Immutable warning events, versions, approvals, and lifecycle rules."""

from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from domain.hazard import Certainty, HazardFinding, HazardType, Severity, Urgency


def _datetime(value: datetime | str) -> datetime:
    return datetime.fromisoformat(value) if isinstance(value, str) else value


class WarningStatus(StrEnum):
    CANDIDATE = "candidate"
    UNDER_REVIEW = "under_review"
    APPROVED = "approved"
    PUBLISHED = "published"
    UPDATED = "updated"
    CANCELLED = "cancelled"
    EXPIRED = "expired"
    REJECTED = "rejected"
    FAILED = "failed"


class ActorRole(StrEnum):
    SYSTEM = "system"
    ANALYST = "analyst"
    APPROVER = "approver"
    PUBLISHER = "publisher"
    ADMIN = "admin"


@dataclass(frozen=True)
class Approval:
    actor_id: str
    role: ActorRole
    decision: str
    reason: str
    decided_at: datetime


@dataclass(frozen=True)
class WarningVersion:
    event_id: str
    version: int
    status: WarningStatus
    finding_id: str
    finding_fingerprint: str
    hazard_type: HazardType
    severity: Severity
    certainty: Certainty
    urgency: Urgency
    location_id: str
    onset: datetime
    expiry: datetime
    source_run_ids: tuple[str, ...]
    rule_version: str
    evidence: tuple[dict[str, Any], ...]
    dedupe_fingerprint: str
    created_at: datetime
    created_by: str
    reason: str | None = None
    approvals: tuple[Approval, ...] = ()
    supersedes_version: int | None = None
    schema_version: int = 1

    @classmethod
    def candidate(
        cls,
        event_id: str,
        finding: HazardFinding,
        source_run_id: str,
        created_at: datetime,
        actor_id: str = "hazard-workflow",
    ) -> "WarningVersion":
        return cls(
            event_id=event_id,
            version=1,
            status=WarningStatus.CANDIDATE,
            finding_id=finding.finding_id,
            finding_fingerprint=finding.fingerprint,
            hazard_type=finding.hazard_type,
            severity=finding.severity,
            certainty=finding.certainty,
            urgency=finding.urgency,
            location_id=finding.location.location_id,
            onset=finding.onset,
            expiry=finding.expiry,
            source_run_ids=(source_run_id,),
            rule_version=finding.rule_version,
            evidence=tuple(asdict(item) for item in finding.evidence),
            dedupe_fingerprint=finding.fingerprint,
            created_at=created_at,
            created_by=actor_id,
        )

    def to_document(self) -> dict[str, Any]:
        document = asdict(self)
        for key in ("status", "hazard_type", "severity", "certainty", "urgency"):
            document[key] = getattr(self, key).value
        document["approvals"] = [
            {**asdict(item), "role": item.role.value} for item in self.approvals
        ]
        return document

    @classmethod
    def from_document(cls, document: dict[str, Any]) -> "WarningVersion":
        return cls(
            event_id=document["event_id"],
            version=document["version"],
            status=WarningStatus(document["status"]),
            finding_id=document["finding_id"],
            finding_fingerprint=document["finding_fingerprint"],
            hazard_type=HazardType(document["hazard_type"]),
            severity=Severity(document["severity"]),
            certainty=Certainty(document["certainty"]),
            urgency=Urgency(document["urgency"]),
            location_id=document["location_id"],
            onset=_datetime(document["onset"]),
            expiry=_datetime(document["expiry"]),
            source_run_ids=tuple(document["source_run_ids"]),
            rule_version=document["rule_version"],
            evidence=tuple(document.get("evidence", ())),
            dedupe_fingerprint=document["dedupe_fingerprint"],
            created_at=_datetime(document["created_at"]),
            created_by=document["created_by"],
            reason=document.get("reason"),
            approvals=tuple(
                Approval(
                    actor_id=item["actor_id"],
                    role=ActorRole(item["role"]),
                    decision=item["decision"],
                    reason=item["reason"],
                    decided_at=_datetime(item["decided_at"]),
                )
                for item in document.get("approvals", ())
            ),
            supersedes_version=document.get("supersedes_version"),
            schema_version=document.get("schema_version", 1),
        )


@dataclass(frozen=True)
class WarningEvent:
    event_id: str
    dedupe_fingerprint: str
    active_version: int
    current_status: WarningStatus
    created_at: datetime
    updated_at: datetime
    schema_version: int = 1

    def to_document(self) -> dict[str, Any]:
        document = asdict(self)
        document["current_status"] = self.current_status.value
        return document

    @classmethod
    def from_document(cls, document: dict[str, Any]) -> "WarningEvent":
        return cls(
            event_id=document["event_id"],
            dedupe_fingerprint=document["dedupe_fingerprint"],
            active_version=document["active_version"],
            current_status=WarningStatus(document["current_status"]),
            created_at=_datetime(document["created_at"]),
            updated_at=_datetime(document["updated_at"]),
            schema_version=document.get("schema_version", 1),
        )


class InvalidWarningTransitionError(ValueError):
    """Raised when a warning lifecycle transition violates policy."""


TRANSITIONS: dict[WarningStatus, frozenset[WarningStatus]] = {
    WarningStatus.CANDIDATE: frozenset(
        {WarningStatus.UNDER_REVIEW, WarningStatus.REJECTED, WarningStatus.FAILED}
    ),
    WarningStatus.UNDER_REVIEW: frozenset(
        {WarningStatus.APPROVED, WarningStatus.REJECTED, WarningStatus.FAILED}
    ),
    WarningStatus.APPROVED: frozenset(
        {WarningStatus.PUBLISHED, WarningStatus.REJECTED, WarningStatus.FAILED}
    ),
    WarningStatus.PUBLISHED: frozenset(
        {WarningStatus.UPDATED, WarningStatus.CANCELLED, WarningStatus.EXPIRED}
    ),
    WarningStatus.UPDATED: frozenset(
        {WarningStatus.UPDATED, WarningStatus.CANCELLED, WarningStatus.EXPIRED}
    ),
    WarningStatus.CANCELLED: frozenset(),
    WarningStatus.EXPIRED: frozenset(),
    WarningStatus.REJECTED: frozenset(),
    WarningStatus.FAILED: frozenset(),
}


ROLE_POLICY: dict[WarningStatus, frozenset[ActorRole]] = {
    WarningStatus.UNDER_REVIEW: frozenset({ActorRole.ANALYST, ActorRole.ADMIN}),
    WarningStatus.APPROVED: frozenset({ActorRole.APPROVER, ActorRole.ADMIN}),
    WarningStatus.PUBLISHED: frozenset({ActorRole.PUBLISHER, ActorRole.ADMIN}),
    WarningStatus.UPDATED: frozenset({ActorRole.PUBLISHER, ActorRole.ADMIN}),
    WarningStatus.CANCELLED: frozenset({ActorRole.APPROVER, ActorRole.ADMIN}),
    WarningStatus.EXPIRED: frozenset({ActorRole.SYSTEM, ActorRole.ADMIN}),
    WarningStatus.REJECTED: frozenset(
        {ActorRole.ANALYST, ActorRole.APPROVER, ActorRole.ADMIN}
    ),
    WarningStatus.FAILED: frozenset({ActorRole.SYSTEM, ActorRole.ADMIN}),
}


def utc_now() -> datetime:
    return datetime.now(UTC)
