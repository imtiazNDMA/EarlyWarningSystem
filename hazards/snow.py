"""Snow rules for northern Pakistan (KPK, Gilgit-Baltistan, Azad Kashmir)."""

from domain.hazard import DataSufficiency, Evidence, Severity
from hazards.base import RuleContext, RuleResult
from hazards.config import SnowThresholds


class SnowRule:
    hazard_type = "snow"
    version = "1.0.0"
    required_daily_fields: tuple[str, ...] = ()
    required_hourly_fields: tuple[str, ...] = ()

    def __init__(self, thresholds: SnowThresholds | None = None):
        self.t = thresholds or SnowThresholds()

    def evaluate(self, ctx: RuleContext) -> RuleResult:
        snow_list = ctx.daily.get("snowfall_sum")
        if snow_list is None:
            snow_list = ctx.hourly.get("snowfall")

        if snow_list is None or not snow_list:
            return RuleResult(
                triggered=False,
                data_sufficiency=DataSufficiency.INSUFFICIENT,
                notes=("no snowfall data available",),
            )

        indexed = [(i, v) for i, v in enumerate(snow_list) if v is not None]
        if not indexed:
            return RuleResult(
                triggered=False,
                data_sufficiency=DataSufficiency.INSUFFICIENT,
                notes=("all snowfall values are null",),
            )

        peak_idx, peak_snow = max(indexed, key=lambda item: item[1])
        if peak_snow < self.t.advisory_cm:
            return RuleResult(
                triggered=False,
                notes=(f"peak snowfall {peak_snow:.1f} cm below advisory threshold",),
            )

        severity = self._classify(peak_snow)
        is_daily = ctx.daily.get("snowfall_sum") is not None
        times = ctx.daily_times if is_daily else ctx.hourly_times
        peak_time = times[peak_idx] if peak_idx < len(times) else ""

        evidence = [
            Evidence(
                field="snowfall",
                value=peak_snow,
                unit="cm",
                timestamp=peak_time,
                source=ctx.run.provider,
                threshold=self._threshold_for(severity),
                exceeded=True,
            )
        ]

        tmax_list = ctx.daily.get("temperature_2m_max")
        notes: list[str] = []
        if tmax_list:
            valid_tmax = [v for v in tmax_list if v is not None]
            if valid_tmax and max(valid_tmax) > 0.0:
                notes.append("rain-snow transition possible (max temp above freezing)")

        return RuleResult(
            triggered=True,
            severity=severity,
            evidence=tuple(evidence),
            data_sufficiency=DataSufficiency.SUFFICIENT,
            notes=tuple(notes),
        )

    def _classify(self, cm: float) -> Severity:
        if cm >= self.t.severe_cm:
            return Severity.SEVERE
        if cm >= self.t.warning_cm:
            return Severity.WARNING
        return Severity.ADVISORY

    def _threshold_for(self, sev: Severity) -> float:
        return {
            Severity.ADVISORY: self.t.advisory_cm,
            Severity.WARNING: self.t.warning_cm,
            Severity.SEVERE: self.t.severe_cm,
            Severity.EXTREME: self.t.severe_cm,
        }[sev]
