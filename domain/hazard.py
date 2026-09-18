"""Deterministic hazard domain types.

Every type is frozen, serializable, and free of I/O.
The LLM never produces or modifies these values.
"""

from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from domain.forecast import Location


class HazardType(StrEnum):
    EXTREME_HEAT = "extreme_heat"
    EXTREME_COLD = "extreme_cold"
    HEAVY_RAIN = "heavy_rain"
    FLASH_FLOOD_PROXY = "flash_flood_proxy"
    WIND = "wind"
    THUNDERSTORM = "thunderstorm"
    SNOW = "snow"
    FOG = "fog"
    COMPOUND = "compound"


class Severity(StrEnum):
    ADVISORY = "advisory"
    WARNING = "warning"
    SEVERE = "severe"
    EXTREME = "extreme"

    @property
    def rank(self) -> int:
        return _SEVERITY_RANK[self]


_SEVERITY_RANK: dict[Severity, int] = {
    Severity.ADVISORY: 0,
    Severity.WARNING: 1,
    Severity.SEVERE: 2,
    Severity.EXTREME: 3,
}


class Certainty(StrEnum):
    LOW = "low"
    MODERATE = "moderate"
    HIGH = "high"
    VERY_HIGH = "very_high"

    @property
    def rank(self) -> int:
        return _CERTAINTY_RANK[self]

    def demote(self, levels: int = 1) -> "Certainty":
        idx = max(0, self.rank - levels)
        return list(_CERTAINTY_RANK.keys())[idx]


_CERTAINTY_RANK: dict[Certainty, int] = {
    Certainty.LOW: 0,
    Certainty.MODERATE: 1,
    Certainty.HIGH: 2,
    Certainty.VERY_HIGH: 3,
}


class Urgency(StrEnum):
    IMMEDIATE = "immediate"
    EARLY = "early"
    LATER = "later"
    OUTLOOK = "outlook"


class DataSufficiency(StrEnum):
    SUFFICIENT = "sufficient"
    PARTIAL = "partial"
    INSUFFICIENT = "insufficient"


@dataclass(frozen=True)
class Evidence:
    """A single data point that supports a hazard finding."""

    field: str
    value: float
    unit: str
    timestamp: str
    source: str
    threshold: float
    exceeded: bool


@dataclass(frozen=True)
class HazardFinding:
    """A deterministic, evidence-backed hazard determination.

    Produced exclusively by the rule engine. The LLM may render
    language for it but must never alter its contents.
    """

    finding_id: str
    hazard_type: HazardType
    severity: Severity
    certainty: Certainty
    urgency: Urgency
    location: Location
    onset: datetime
    expiry: datetime
    lead_time_hours: float
    evidence: tuple[Evidence, ...]
    rule_version: str
    data_sufficiency: DataSufficiency
    ensemble_spread: float | None = None
    model_agreement: float | None = None
    fingerprint: str = ""
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    def to_document(self) -> dict[str, Any]:
        doc = asdict(self)
        doc["hazard_type"] = self.hazard_type.value
        doc["severity"] = self.severity.value
        doc["certainty"] = self.certainty.value
        doc["urgency"] = self.urgency.value
        doc["data_sufficiency"] = self.data_sufficiency.value
        doc["onset"] = self.onset.isoformat()
        doc["expiry"] = self.expiry.isoformat()
        doc["created_at"] = self.created_at.isoformat()
        doc["evidence"] = [asdict(e) for e in self.evidence]
        return doc

    @classmethod
    def from_document(cls, doc: dict[str, Any]) -> "HazardFinding":
        return cls(
            finding_id=doc["finding_id"],
            hazard_type=HazardType(doc["hazard_type"]),
            severity=Severity(doc["severity"]),
            certainty=Certainty(doc["certainty"]),
            urgency=Urgency(doc["urgency"]),
            location=Location(**doc["location"]),
            onset=datetime.fromisoformat(doc["onset"]),
            expiry=datetime.fromisoformat(doc["expiry"]),
            lead_time_hours=doc["lead_time_hours"],
            evidence=tuple(Evidence(**e) for e in doc.get("evidence", [])),
            rule_version=doc["rule_version"],
            data_sufficiency=DataSufficiency(doc["data_sufficiency"]),
            ensemble_spread=doc.get("ensemble_spread"),
            model_agreement=doc.get("model_agreement"),
            fingerprint=doc.get("fingerprint", ""),
            created_at=datetime.fromisoformat(doc["created_at"]),
        )
