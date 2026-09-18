"""Rule protocol and context for the deterministic hazard engine."""

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from domain.forecast import EnsembleCorroboration, ForecastRun, Location
from domain.hazard import DataSufficiency, Severity


@dataclass(frozen=True)
class RuleContext:
    """Immutable context passed to every rule evaluation.

    Contains all data a rule needs. No I/O, no network, no DB.
    """

    run: ForecastRun
    location: Location
    now: datetime
    lead_time_hours: float
    ensemble: EnsembleCorroboration | None = None
    window_start: datetime | None = None
    window_end: datetime | None = None

    @property
    def daily(self) -> dict:
        return self.run.payload.get("daily", {})

    @property
    def hourly(self) -> dict:
        return self.run.payload.get("hourly", {})

    @property
    def daily_times(self) -> list[str]:
        return self.daily.get("time", [])

    @property
    def hourly_times(self) -> list[str]:
        return self.hourly.get("time", [])


@dataclass(frozen=True)
class RuleResult:
    """Result of a single rule evaluation."""

    triggered: bool
    severity: Severity | None = None
    evidence: tuple = ()
    data_sufficiency: DataSufficiency = DataSufficiency.SUFFICIENT
    notes: tuple[str, ...] = ()


class HazardRule(Protocol):
    """Protocol that every hazard rule must satisfy."""

    hazard_type: str
    version: str
    required_daily_fields: tuple[str, ...]
    required_hourly_fields: tuple[str, ...]

    def evaluate(self, context: RuleContext) -> RuleResult: ...
