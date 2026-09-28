"""Immutable sandbox publication and outbox records."""

from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Any


@dataclass(frozen=True)
class SandboxPublication:
    """One warning version published to the operations sandbox."""

    publication_id: str
    event_id: str
    warning_version: int
    channel: str
    actor_id: str
    published_at: datetime
    payload: dict[str, Any]

    def to_document(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_document(cls, document: dict[str, Any]) -> "SandboxPublication":
        published_at = document["published_at"]
        if isinstance(published_at, str):
            published_at = datetime.fromisoformat(published_at)
        return cls(
            publication_id=document["publication_id"],
            event_id=document["event_id"],
            warning_version=document["warning_version"],
            channel=document["channel"],
            actor_id=document["actor_id"],
            published_at=published_at,
            payload=document["payload"],
        )


@dataclass(frozen=True)
class OutboxMessage:
    """Idempotent delivery request created atomically with publication."""

    message_id: str
    publication_id: str
    channel: str
    status: str
    created_at: datetime
    payload: dict[str, Any]

    def to_document(self) -> dict[str, Any]:
        return asdict(self)
