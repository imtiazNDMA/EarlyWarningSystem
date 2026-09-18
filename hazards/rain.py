"""Heavy rain and flash-flood proxy rules for Pakistan.

Uses hourly precipitation intensity and 24-hour accumulations.
Flash-flood proxy requires high intensity + short duration.
River flood is NEVER inferred without hydrologic evidence.
"""

from domain.hazard import DataSufficiency, Evidence, Severity
from hazards.base import RuleContext, RuleResult
from hazards.config import RainThresholds


class HeavyRainRule:
    hazard_type = "heavy_rain"
    version = "1.0.0"
    required_daily_fields: tuple[str, ...] = ()
    required_hourly_fields: tuple[str, ...] = ()

    def __init__(self, thresholds: RainThresholds | None = None):
        self.t = thresholds or RainThresholds()

    def evaluate(self, ctx: RuleContext) -> RuleResult:
        precip_hourly = ctx.hourly.get("precipitation")
        precip_daily = ctx.daily.get("precipitation_sum")

        if precip_hourly is None and precip_daily is None:
            return RuleResult(
                triggered=False,
                data_sufficiency=DataSufficiency.INSUFFICIENT,
                notes=("no precipitation data available",),
            )

        severity: Severity | None = None
        evidence: list[Evidence] = []
        notes: list[str] = []
        sufficiency = DataSufficiency.SUFFICIENT

        hourly_sev, hourly_ev, sufficiency, notes = self._check_hourly(
            precip_hourly, ctx, sufficiency, notes
        )
        if hourly_sev is not None:
            severity = hourly_sev
            evidence.extend(hourly_ev)

        daily_sev, daily_ev, sufficiency, notes = self._check_daily(
            precip_daily, ctx, sufficiency, notes
        )
        if daily_sev is not None:
            if severity is None or daily_sev.rank > severity.rank:
                severity = daily_sev
            evidence.extend(daily_ev)

        if severity is None:
            return RuleResult(
                triggered=False,
                data_sufficiency=sufficiency,
                notes=tuple(notes),
            )

        return RuleResult(
            triggered=True,
            severity=severity,
            evidence=tuple(evidence),
            data_sufficiency=sufficiency,
            notes=tuple(notes),
        )

    def _classify_hourly(self, mm_per_h: float) -> Severity | None:
        if mm_per_h >= self.t.severe_hourly:
            return Severity.SEVERE
        if mm_per_h >= self.t.warning_hourly:
            return Severity.WARNING
        if mm_per_h >= self.t.advisory_hourly:
            return Severity.ADVISORY
        return None

    def _classify_daily(self, mm_24h: float) -> Severity | None:
        if mm_24h >= self.t.severe_24h:
            return Severity.SEVERE
        if mm_24h >= self.t.warning_24h:
            return Severity.WARNING
        if mm_24h >= self.t.advisory_24h:
            return Severity.ADVISORY
        return None

    def _hourly_threshold(self, sev: Severity) -> float:
        return {
            Severity.ADVISORY: self.t.advisory_hourly,
            Severity.WARNING: self.t.warning_hourly,
            Severity.SEVERE: self.t.severe_hourly,
            Severity.EXTREME: self.t.severe_hourly,
        }[sev]

    def _daily_threshold(self, sev: Severity) -> float:
        return {
            Severity.ADVISORY: self.t.advisory_24h,
            Severity.WARNING: self.t.warning_24h,
            Severity.SEVERE: self.t.severe_24h,
            Severity.EXTREME: self.t.severe_24h,
        }[sev]

    def _check_hourly(
        self,
        precip_hourly: list | None,
        ctx: RuleContext,
        sufficiency: DataSufficiency,
        notes: list[str],
    ) -> tuple[Severity | None, list[Evidence], DataSufficiency, list[str]]:
        if not precip_hourly:
            return None, [], DataSufficiency.PARTIAL, notes + [
                "hourly precipitation unavailable"
            ]
        indexed = [(i, v) for i, v in enumerate(precip_hourly) if v is not None]
        if not indexed:
            return None, [], DataSufficiency.PARTIAL, notes + [
                "all hourly precipitation values are null"
            ]
        idx, peak = max(indexed, key=lambda item: item[1])
        ts = ctx.hourly_times[idx] if idx < len(ctx.hourly_times) else ""
        sev = self._classify_hourly(peak)
        if sev is None:
            return None, [], sufficiency, notes
        ev = [
            Evidence(
                field="precipitation_hourly",
                value=peak,
                unit="mm/h",
                timestamp=ts,
                source=ctx.run.provider,
                threshold=self._hourly_threshold(sev),
                exceeded=True,
            )
        ]
        return sev, ev, sufficiency, notes

    def _check_daily(
        self,
        precip_daily: list | None,
        ctx: RuleContext,
        sufficiency: DataSufficiency,
        notes: list[str],
    ) -> tuple[Severity | None, list[Evidence], DataSufficiency, list[str]]:
        if not precip_daily:
            new_suff = (
                DataSufficiency.PARTIAL
                if sufficiency == DataSufficiency.SUFFICIENT
                else sufficiency
            )
            return None, [], new_suff, notes + ["daily precipitation unavailable"]
        indexed = [(i, v) for i, v in enumerate(precip_daily) if v is not None]
        if not indexed:
            new_suff = (
                DataSufficiency.PARTIAL
                if sufficiency == DataSufficiency.SUFFICIENT
                else sufficiency
            )
            return None, [], new_suff, notes + [
                "all daily precipitation values are null"
            ]
        idx, peak = max(indexed, key=lambda item: item[1])
        ts = ctx.daily_times[idx] if idx < len(ctx.daily_times) else ""
        sev = self._classify_daily(peak)
        if sev is None:
            return None, [], sufficiency, notes
        ev = [
            Evidence(
                field="precipitation_24h",
                value=peak,
                unit="mm/24h",
                timestamp=ts,
                source=ctx.run.provider,
                threshold=self._daily_threshold(sev),
                exceeded=True,
            )
        ]
        return sev, ev, sufficiency, notes


class FlashFloodProxyRule:
    """Proxy indicator for flash-flood potential.

    Requires BOTH high hourly intensity AND high 24h accumulation.
    Does NOT claim river flood — only flash-flood potential.
    """

    hazard_type = "flash_flood_proxy"
    version = "1.0.0"
    required_daily_fields = ("precipitation_sum",)
    required_hourly_fields = ("precipitation",)

    def __init__(self, thresholds: RainThresholds | None = None):
        self.t = thresholds or RainThresholds()

    def evaluate(self, ctx: RuleContext) -> RuleResult:
        precip_hourly = ctx.hourly.get("precipitation")
        precip_daily = ctx.daily.get("precipitation_sum")

        if precip_hourly is None or precip_daily is None:
            return RuleResult(
                triggered=False,
                data_sufficiency=DataSufficiency.INSUFFICIENT,
                notes=(
                    "flash-flood proxy requires both hourly and daily precipitation",
                ),
            )

        valid_h = [v for v in precip_hourly if v is not None]
        valid_d = [v for v in precip_daily if v is not None]

        if not valid_h or not valid_d:
            return RuleResult(
                triggered=False,
                data_sufficiency=DataSufficiency.INSUFFICIENT,
                notes=("insufficient precipitation data for flash-flood proxy",),
            )

        peak_hourly = max(valid_h)
        peak_daily = max(valid_d)

        intensity_ok = peak_hourly >= self.t.flash_flood_hourly
        accumulation_ok = peak_daily >= self.t.flash_flood_24h

        if not (intensity_ok and accumulation_ok):
            return RuleResult(
                triggered=False,
                notes=(
                    f"flash-flood proxy not met: peak_hourly={peak_hourly:.1f}mm/h "
                    f"(need {self.t.flash_flood_hourly}), peak_24h={peak_daily:.1f}mm "
                    f"(need {self.t.flash_flood_24h})",
                ),
            )

        severity = Severity.WARNING
        if peak_hourly >= self.t.severe_hourly and peak_daily >= self.t.severe_24h:
            severity = Severity.SEVERE

        peak_h_idx = valid_h.index(peak_hourly)
        peak_h_time = (
            ctx.hourly_times[peak_h_idx] if peak_h_idx < len(ctx.hourly_times) else ""
        )
        peak_d_idx = valid_d.index(peak_daily)
        peak_d_date = (
            ctx.daily_times[peak_d_idx] if peak_d_idx < len(ctx.daily_times) else ""
        )

        evidence = [
            Evidence(
                field="precipitation_hourly",
                value=peak_hourly,
                unit="mm/h",
                timestamp=peak_h_time,
                source=ctx.run.provider,
                threshold=self.t.flash_flood_hourly,
                exceeded=True,
            ),
            Evidence(
                field="precipitation_24h",
                value=peak_daily,
                unit="mm/24h",
                timestamp=peak_d_date,
                source=ctx.run.provider,
                threshold=self.t.flash_flood_24h,
                exceeded=True,
            ),
        ]

        return RuleResult(
            triggered=True,
            severity=severity,
            evidence=tuple(evidence),
            data_sufficiency=DataSufficiency.SUFFICIENT,
            notes=(
                "flash-flood potential: high intensity + high accumulation",
                "NOT a river flood determination — requires hydrologic evidence",
            ),
        )
