"""Application service for deterministic findings and warning lifecycle."""

import json
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from uuid import uuid4

from domain.forecast import ForecastRun
from domain.hazard import HazardFinding
from domain.publication import OutboxMessage, SandboxPublication
from domain.warning import (
    ROLE_POLICY,
    TRANSITIONS,
    ActorRole,
    Approval,
    InvalidWarningTransitionError,
    WarningEvent,
    WarningStatus,
    WarningVersion,
)
from hazards import HazardEngine, default_engine
from repositories.base import Repository


class HazardWorkflowService:
    """Persist findings and advance immutable warning versions."""

    def __init__(
        self,
        repository: Repository,
        engine: HazardEngine | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.repository = repository
        self.engine = engine or default_engine()
        self.clock = clock or (lambda: datetime.now(UTC))

    def process_forecast(self, run: ForecastRun) -> list[WarningEvent]:
        events = []
        for finding in self.engine.evaluate(run, self.clock()):
            self.repository.save_hazard_finding(finding)
            events.append(self._ensure_candidate(finding, run.run_id))
        return events

    def events_for_runs(self, run_ids: set[str]) -> list[WarningEvent]:
        """Return deterministic warning candidates linked to source runs."""
        return self.repository.list_warning_events(run_ids)

    def list_events(self, status: WarningStatus | None = None) -> list[WarningEvent]:
        """List warning events, optionally filtered by current status."""
        events = self.repository.list_warning_events()
        if status is not None:
            events = [event for event in events if event.current_status == status]
        return sorted(events, key=lambda event: event.updated_at, reverse=True)

    def get_event_detail(self, event_id: str) -> dict:
        """Return the active canonical warning, finding, and audit history."""
        event = self.repository.get_warning_event(event_id)
        if event is None:
            raise KeyError(f"warning event not found: {event_id}")
        version = self.repository.get_warning_version(
            event.event_id, event.active_version
        )
        if version is None:
            raise RuntimeError("active warning version is missing")
        finding = self.repository.get_hazard_finding(version.finding_fingerprint)
        if finding is None:
            raise RuntimeError("hazard finding is missing")
        publication = self.repository.get_sandbox_publication(
            event.event_id, event.active_version
        )
        return {
            "event": event.to_document(),
            "version": version.to_document(),
            "finding": finding.to_document(),
            "audit": self.repository.list_warning_audit_events(event.event_id),
            "sandbox_publication": (
                publication.to_document() if publication else None
            ),
        }

    def publish_to_sandbox(
        self, event_id: str, actor_id: str, role: ActorRole, reason: str
    ) -> tuple[WarningVersion, SandboxPublication, bool]:
        """Publish one approved version and atomically create its outbox message."""
        event = self.repository.get_warning_event(event_id)
        if event is None:
            raise KeyError(f"warning event not found: {event_id}")
        current = self.repository.get_warning_version(event_id, event.active_version)
        if current is None:
            raise RuntimeError("active warning version is missing")
        if current.status == WarningStatus.PUBLISHED:
            existing = self.repository.get_sandbox_publication(
                event_id, current.version
            )
            if existing is None:
                raise RuntimeError("published warning has no sandbox publication")
            return current, existing, False

        self._validate_transition(
            current,
            WarningStatus.PUBLISHED,
            actor_id,
            role,
            reason,
        )
        now = self.clock()
        approval = Approval(
            actor_id=actor_id,
            role=role,
            decision=WarningStatus.PUBLISHED.value,
            reason=reason.strip(),
            decided_at=now,
        )
        published = replace(
            current,
            version=current.version + 1,
            status=WarningStatus.PUBLISHED,
            created_at=now,
            created_by=actor_id,
            reason=reason.strip(),
            approvals=current.approvals + (approval,),
            supersedes_version=current.version,
        )
        updated_event = replace(
            event,
            active_version=published.version,
            current_status=WarningStatus.PUBLISHED,
            updated_at=now,
        )
        publication = SandboxPublication(
            publication_id=f"pub_{event_id}_{published.version}",
            event_id=event_id,
            warning_version=published.version,
            channel="operations-dashboard-sandbox",
            actor_id=actor_id,
            published_at=published.created_at,
            payload=json.loads(
                json.dumps(published.to_document(), default=str)
            ),
        )
        message = OutboxMessage(
            message_id=f"outbox_{event_id}_{published.version}",
            publication_id=publication.publication_id,
            channel=publication.channel,
            status="pending",
            created_at=published.created_at,
            payload=publication.to_document(),
        )
        if not self.repository.publish_warning_to_sandbox(
            updated_event, published, publication, message
        ):
            existing = self.repository.get_sandbox_publication(
                event_id, published.version
            )
            if existing is None:
                raise RuntimeError("sandbox publication transaction failed")
            return published, existing, False
        return published, publication, True

    def _ensure_candidate(
        self, finding: HazardFinding, source_run_id: str
    ) -> WarningEvent:
        existing = self.repository.get_warning_by_fingerprint(finding.fingerprint)
        if existing is not None:
            return existing

        now = self.clock()
        event_id = f"warn_{uuid4().hex}"
        version = WarningVersion.candidate(
            event_id=event_id,
            finding=finding,
            source_run_id=source_run_id,
            created_at=now,
        )
        event = WarningEvent(
            event_id=event_id,
            dedupe_fingerprint=finding.fingerprint,
            active_version=1,
            current_status=WarningStatus.CANDIDATE,
            created_at=now,
            updated_at=now,
        )
        if self.repository.create_warning(event, version):
            return event
        concurrent = self.repository.get_warning_by_fingerprint(finding.fingerprint)
        if concurrent is None:
            raise RuntimeError("warning creation failed without an existing event")
        return concurrent

    def transition(
        self,
        event_id: str,
        target: WarningStatus,
        actor_id: str,
        role: ActorRole,
        reason: str,
    ) -> WarningVersion:
        event = self.repository.get_warning_event(event_id)
        if event is None:
            raise KeyError(f"warning event not found: {event_id}")
        current = self.repository.get_warning_version(
            event.event_id, event.active_version
        )
        if current is None:
            raise RuntimeError("active warning version is missing")
        self._validate_transition(current, target, actor_id, role, reason)

        now = self.clock()
        approval = Approval(
            actor_id=actor_id,
            role=role,
            decision=target.value,
            reason=reason.strip(),
            decided_at=now,
        )
        version = replace(
            current,
            version=current.version + 1,
            status=target,
            created_at=now,
            created_by=actor_id,
            reason=reason.strip(),
            approvals=current.approvals + (approval,),
            supersedes_version=current.version,
        )
        updated_event = replace(
            event,
            active_version=version.version,
            current_status=target,
            updated_at=now,
        )
        self.repository.save_warning_transition(updated_event, version)
        return version

    @staticmethod
    def _validate_transition(
        current: WarningVersion,
        target: WarningStatus,
        actor_id: str,
        role: ActorRole,
        reason: str,
    ) -> None:
        if target not in TRANSITIONS[current.status]:
            raise InvalidWarningTransitionError(
                f"cannot transition {current.status.value} to {target.value}"
            )
        if role not in ROLE_POLICY[target]:
            raise InvalidWarningTransitionError(
                f"role {role.value} cannot transition to {target.value}"
            )
        if not reason.strip():
            raise InvalidWarningTransitionError("transition reason is required")
        if target in {WarningStatus.APPROVED, WarningStatus.PUBLISHED}:
            prior_actor_ids = {
                current.created_by,
                *(item.actor_id for item in current.approvals),
            }
            if actor_id in prior_actor_ids:
                raise InvalidWarningTransitionError(
                    "actor must be separate from prior workflow actors"
                )
