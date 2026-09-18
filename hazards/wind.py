"""Wind and thunderstorm rules for Pakistan.

Uses gust and sustained wind speeds. Thunderstorm requires
convective indicators (gusts + precipitation).
"""

from domain.hazard import DataSufficiency, Evidence, Severity
from hazards.base import RuleContext, RuleResult
from hazards.config import ThunderstormThresholds, WindThresholds


class WindRule:
    hazard_type = "wind"
    version = "1.0.0"
    required_daily_fields: tuple[str, ...] = ()
    required_hourly_fields: tuple[str, ...] = ()

    def __init__(self, thresholds: WindThresholds | None = None):
        self.t = thresholds or WindThresholds()

    def evaluate(self, ctx: RuleContext) -> RuleResult:
        gust_list = ctx.hourly.get("wind_gusts_10m")
        sustained_list = ctx.hourly.get("wind_speed_10m")

        if gust_list is None and sustained_list is None:
            return RuleResult(
                triggered=False,
                data_sufficiency=DataSufficiency.INSUFFICIENT,
                notes=("no wind data available",),
            )

        severity: Severity | None = None
        evidence: list[Evidence] = []
        notes: list[str] = []
        sufficiency = DataSufficiency.SUFFICIENT

        gust_sev, gust_ev, sufficiency, notes = self._check_gusts(
            gust_list, ctx, sufficiency, notes
        )
        if gust_sev is not None:
            severity = gust_sev
            evidence.extend(gust_ev)

        sustained_sev, sustained_ev, sufficiency, notes = self._check_sustained(
            sustained_list, ctx, sufficiency, notes
        )
        if sustained_sev is not None:
            if severity is None or sustained_sev.rank > severity.rank:
                severity = sustained_sev
            evidence.extend(sustained_ev)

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

    def _classify_gust(self, kmh: float) -> Severity | None:
        if kmh >= self.t.severe_gust:
            return Severity.SEVERE
        if kmh >= self.t.warning_gust:
            return Severity.WARNING
        if kmh >= self.t.advisory_gust:
            return Severity.ADVISORY
        return None

    def _classify_sustained(self, kmh: float) -> Severity | None:
        if kmh >= self.t.severe_sustained:
            return Severity.SEVERE
        if kmh >= self.t.warning_sustained:
            return Severity.WARNING
        if kmh >= self.t.advisory_sustained:
            return Severity.ADVISORY
        return None

    def _gust_threshold(self, sev: Severity) -> float:
        return {
            Severity.ADVISORY: self.t.advisory_gust,
            Severity.WARNING: self.t.warning_gust,
            Severity.SEVERE: self.t.severe_gust,
            Severity.EXTREME: self.t.severe_gust,
        }[sev]

    def _sustained_threshold(self, sev: Severity) -> float:
        return {
            Severity.ADVISORY: self.t.advisory_sustained,
            Severity.WARNING: self.t.warning_sustained,
            Severity.SEVERE: self.t.severe_sustained,
            Severity.EXTREME: self.t.severe_sustained,
        }[sev]

    def _check_gusts(
        self,
        values: list | None,
        ctx: RuleContext,
        sufficiency: DataSufficiency,
        notes: list[str],
    ) -> tuple[Severity | None, list[Evidence], DataSufficiency, list[str]]:
        if not values:
            return None, [], DataSufficiency.PARTIAL, notes + [
                "gust data unavailable"
            ]
        indexed = [(i, value) for i, value in enumerate(values) if value is not None]
        if not indexed:
            return None, [], DataSufficiency.PARTIAL, notes + [
                "all gust values are null"
            ]
        index, peak = max(indexed, key=lambda item: item[1])
        severity = self._classify_gust(peak)
        if severity is None:
            return None, [], sufficiency, notes
        timestamp = ctx.hourly_times[index] if index < len(ctx.hourly_times) else ""
        evidence = [
            Evidence(
                field="wind_gusts_10m",
                value=peak,
                unit="km/h",
                timestamp=timestamp,
                source=ctx.run.provider,
                threshold=self._gust_threshold(severity),
                exceeded=True,
            )
        ]
        return severity, evidence, sufficiency, notes

    def _check_sustained(
        self,
        values: list | None,
        ctx: RuleContext,
        sufficiency: DataSufficiency,
        notes: list[str],
    ) -> tuple[Severity | None, list[Evidence], DataSufficiency, list[str]]:
        if not values:
            return None, [], sufficiency, notes
        indexed = [(i, value) for i, value in enumerate(values) if value is not None]
        if not indexed:
            new_sufficiency = (
                DataSufficiency.PARTIAL
                if sufficiency == DataSufficiency.SUFFICIENT
                else sufficiency
            )
            return None, [], new_sufficiency, notes + [
                "all sustained wind values are null"
            ]
        index, peak = max(indexed, key=lambda item: item[1])
        severity = self._classify_sustained(peak)
        if severity is None:
            return None, [], sufficiency, notes
        timestamp = ctx.hourly_times[index] if index < len(ctx.hourly_times) else ""
        evidence = [
            Evidence(
                field="wind_speed_10m",
                value=peak,
                unit="km/h",
                timestamp=timestamp,
                source=ctx.run.provider,
                threshold=self._sustained_threshold(severity),
                exceeded=True,
            )
        ]
        return severity, evidence, sufficiency, notes


class ThunderstormRule:
    hazard_type = "thunderstorm"
    version = "1.0.0"
    required_daily_fields: tuple[str, ...] = ()
    required_hourly_fields = ("wind_gusts_10m", "precipitation")

    def __init__(self, thresholds: ThunderstormThresholds | None = None):
        self.t = thresholds or ThunderstormThresholds()

    def evaluate(self, ctx: RuleContext) -> RuleResult:
        gust_list = ctx.hourly.get("wind_gusts_10m")
        precip_list = ctx.hourly.get("precipitation")

        if gust_list is None or precip_list is None:
            return RuleResult(
                triggered=False,
                data_sufficiency=DataSufficiency.INSUFFICIENT,
                notes=("thunderstorm requires both gust and precipitation data",),
            )

        valid_gusts = [v for v in gust_list if v is not None]
        valid_precip = [v for v in precip_list if v is not None]

        if not valid_gusts or not valid_precip:
            return RuleResult(
                triggered=False,
                data_sufficiency=DataSufficiency.INSUFFICIENT,
                notes=("insufficient data for thunderstorm evaluation",),
            )

        peak_gust = max(valid_gusts)
        peak_precip = max(valid_precip)

        if peak_gust < self.t.advisory_gust:
            return RuleResult(
                triggered=False,
                notes=(f"peak gust {peak_gust:.0f} km/h below advisory threshold",),
            )

        if peak_precip < 1.0:
            return RuleResult(
                triggered=False,
                notes=("no significant precipitation for thunderstorm",),
            )

        severity = Severity.ADVISORY
        if peak_gust >= self.t.warning_gust:
            severity = Severity.WARNING

        peak_idx = valid_gusts.index(peak_gust)
        peak_time = (
            ctx.hourly_times[peak_idx] if peak_idx < len(ctx.hourly_times) else ""
        )

        evidence = [
            Evidence(
                field="wind_gusts_10m",
                value=peak_gust,
                unit="km/h",
                timestamp=peak_time,
                source=ctx.run.provider,
                threshold=self.t.advisory_gust,
                exceeded=True,
            ),
            Evidence(
                field="precipitation",
                value=peak_precip,
                unit="mm/h",
                timestamp=peak_time,
                source=ctx.run.provider,
                threshold=1.0,
                exceeded=True,
            ),
        ]

        return RuleResult(
            triggered=True,
            severity=severity,
            evidence=tuple(evidence),
            data_sufficiency=DataSufficiency.SUFFICIENT,
            notes=("thunderstorm: convective gusts + precipitation",),
        )
