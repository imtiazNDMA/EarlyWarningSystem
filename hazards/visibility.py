"""Fog/visibility rules for Pakistan.

Uses hourly visibility data. Critical for road and aviation safety.
"""

from domain.hazard import DataSufficiency, Evidence, Severity
from hazards.base import RuleContext, RuleResult
from hazards.config import FogThresholds


class FogRule:
    hazard_type = "fog"
    version = "1.0.0"
    required_daily_fields: tuple[str, ...] = ()
    required_hourly_fields = ("visibility",)

    def __init__(self, thresholds: FogThresholds | None = None):
        self.t = thresholds or FogThresholds()

    def evaluate(self, ctx: RuleContext) -> RuleResult:
        vis_list = ctx.hourly.get("visibility")
        if vis_list is None or not vis_list:
            return RuleResult(
                triggered=False,
                data_sufficiency=DataSufficiency.INSUFFICIENT,
                notes=("no visibility data available",),
            )

        indexed = [(i, v) for i, v in enumerate(vis_list) if v is not None]
        if not indexed:
            return RuleResult(
                triggered=False,
                data_sufficiency=DataSufficiency.INSUFFICIENT,
                notes=("all visibility values are null",),
            )

        min_idx, min_vis = min(indexed, key=lambda item: item[1])
        if min_vis > self.t.advisory_visibility_m:
            return RuleResult(
                triggered=False,
                notes=(f"minimum visibility {min_vis:.0f} m above advisory threshold",),
            )

        severity = self._classify(min_vis)
        min_time = ctx.hourly_times[min_idx] if min_idx < len(ctx.hourly_times) else ""

        evidence = [
            Evidence(
                field="visibility",
                value=min_vis,
                unit="m",
                timestamp=min_time,
                source=ctx.run.provider,
                threshold=self._threshold_for(severity),
                exceeded=True,
            )
        ]

        return RuleResult(
            triggered=True,
            severity=severity,
            evidence=tuple(evidence),
            data_sufficiency=DataSufficiency.SUFFICIENT,
            notes=(f"reduced visibility: min {min_vis:.0f} m",),
        )

    def _classify(self, meters: float) -> Severity:
        if meters <= self.t.severe_visibility_m:
            return Severity.SEVERE
        if meters <= self.t.warning_visibility_m:
            return Severity.WARNING
        return Severity.ADVISORY

    def _threshold_for(self, sev: Severity) -> float:
        return {
            Severity.ADVISORY: self.t.advisory_visibility_m,
            Severity.WARNING: self.t.warning_visibility_m,
            Severity.SEVERE: self.t.severe_visibility_m,
            Severity.EXTREME: self.t.severe_visibility_m,
        }[sev]
