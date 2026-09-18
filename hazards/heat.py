"""Extreme heat and cold rules for Pakistan.

Uses PMD-aligned thresholds. Evaluates daily max/min temperature,
apparent temperature, overnight minimums, and multi-day duration.
"""

from domain.hazard import DataSufficiency, Evidence, Severity
from hazards.base import RuleContext, RuleResult
from hazards.config import ColdThresholds, HeatThresholds


class ExtremeHeatRule:
    hazard_type = "extreme_heat"
    version = "1.0.0"
    required_daily_fields = ("temperature_2m_max",)
    required_hourly_fields: tuple[str, ...] = ()

    def __init__(self, thresholds: HeatThresholds | None = None):
        self.t = thresholds or HeatThresholds()

    def evaluate(self, ctx: RuleContext) -> RuleResult:
        tmax_list = ctx.daily.get("temperature_2m_max")
        tmin_list = ctx.daily.get("temperature_2m_min")
        apparent_list = ctx.hourly.get("apparent_temperature")
        humidity_list = ctx.hourly.get("relative_humidity_2m")

        if tmax_list is None or not tmax_list:
            return RuleResult(
                triggered=False,
                data_sufficiency=DataSufficiency.INSUFFICIENT,
                notes=("missing daily max temperature",),
            )

        indexed_tmax = [(i, v) for i, v in enumerate(tmax_list) if v is not None]
        if not indexed_tmax:
            return RuleResult(
                triggered=False,
                data_sufficiency=DataSufficiency.INSUFFICIENT,
                notes=("all daily max temperature values are null",),
            )

        peak_idx, peak_tmax = max(indexed_tmax, key=lambda item: item[1])
        peak_date = ctx.daily_times[peak_idx] if peak_idx < len(ctx.daily_times) else ""

        severity = self._classify(peak_tmax)
        if severity is None:
            return RuleResult(triggered=False)

        evidence = [
            Evidence(
                field="temperature_2m_max",
                value=peak_tmax,
                unit="degC",
                timestamp=peak_date,
                source=ctx.run.provider,
                threshold=self._threshold_for(severity),
                exceeded=True,
            )
        ]

        sufficiency = DataSufficiency.SUFFICIENT
        notes: list[str] = []

        severity, evidence, sufficiency, notes = self._check_apparent(
            apparent_list, ctx, peak_date, severity, evidence, sufficiency, notes
        )
        severity, evidence, sufficiency, notes = self._check_overnight(
            tmin_list, ctx, peak_date, severity, evidence, sufficiency, notes
        )
        sufficiency, notes = self._check_humidity(
            humidity_list, sufficiency, notes
        )

        consecutive_hot = self._consecutive_hot_days(tmax_list)
        if consecutive_hot >= self.t.heat_wave_days:
            notes.append(f"heat wave: {consecutive_hot} consecutive days >= 38C")
            severity = self._escalate(severity, 1)

        return RuleResult(
            triggered=True,
            severity=severity,
            evidence=tuple(evidence),
            data_sufficiency=sufficiency,
            notes=tuple(notes),
        )

    def _classify(self, tmax: float) -> Severity | None:
        if tmax >= self.t.extreme_max:
            return Severity.EXTREME
        if tmax >= self.t.severe_max:
            return Severity.SEVERE
        if tmax >= self.t.warning_max:
            return Severity.WARNING
        if tmax >= self.t.advisory_max:
            return Severity.ADVISORY
        return None

    def _threshold_for(self, severity: Severity) -> float:
        return {
            Severity.ADVISORY: self.t.advisory_max,
            Severity.WARNING: self.t.warning_max,
            Severity.SEVERE: self.t.severe_max,
            Severity.EXTREME: self.t.extreme_max,
        }[severity]

    def _escalate(self, severity: Severity, levels: int) -> Severity:
        order = [Severity.ADVISORY, Severity.WARNING, Severity.SEVERE, Severity.EXTREME]
        idx = min(order.index(severity) + levels, len(order) - 1)
        return order[idx]

    def _consecutive_hot_days(self, tmax_list: list | None) -> int:
        if not tmax_list:
            return 0
        count = 0
        max_count = 0
        for v in tmax_list:
            if v is not None and v >= self.t.advisory_max:
                count += 1
                max_count = max(max_count, count)
            else:
                count = 0
        return max_count

    def _check_apparent(
        self,
        apparent_list: list | None,
        ctx: RuleContext,
        peak_date: str,
        severity: Severity,
        evidence: list,
        sufficiency: DataSufficiency,
        notes: list[str],
    ) -> tuple[Severity, list, DataSufficiency, list[str]]:
        if not apparent_list:
            return severity, evidence, DataSufficiency.PARTIAL, notes + [
                "apparent temperature unavailable"
            ]
        valid = [v for v in apparent_list if v is not None]
        if not valid:
            return severity, evidence, DataSufficiency.PARTIAL, notes + [
                "apparent temperature unavailable"
            ]
        peak = max(valid)
        if peak >= self.t.advisory_apparent:
            evidence.append(
                Evidence(
                    field="apparent_temperature",
                    value=peak,
                    unit="degC",
                    timestamp=peak_date,
                    source=ctx.run.provider,
                    threshold=self.t.advisory_apparent,
                    exceeded=True,
                )
            )
            if peak >= self.t.severe_apparent:
                severity = self._escalate(severity, 1)
        return severity, evidence, sufficiency, notes

    def _check_overnight(
        self,
        tmin_list: list | None,
        ctx: RuleContext,
        peak_date: str,
        severity: Severity,
        evidence: list,
        sufficiency: DataSufficiency,
        notes: list[str],
    ) -> tuple[Severity, list, DataSufficiency, list[str]]:
        if not tmin_list:
            return severity, evidence, sufficiency, notes
        valid = [v for v in tmin_list if v is not None]
        if not valid:
            return severity, evidence, DataSufficiency.PARTIAL, notes + [
                "daily min temperature unavailable"
            ]
        min_night = min(valid)
        if min_night >= self.t.min_night_advisory:
            evidence.append(
                Evidence(
                    field="temperature_2m_min",
                    value=min_night,
                    unit="degC",
                    timestamp=peak_date,
                    source=ctx.run.provider,
                    threshold=self.t.min_night_advisory,
                    exceeded=True,
                )
            )
            notes.append("no overnight relief (min >= 28C)")
            severity = self._escalate(severity, 1)
        return severity, evidence, sufficiency, notes

    def _check_humidity(
        self,
        humidity_list: list | None,
        sufficiency: DataSufficiency,
        notes: list[str],
    ) -> tuple[DataSufficiency, list[str]]:
        if not humidity_list:
            return sufficiency, notes
        valid = [v for v in humidity_list if v is not None]
        if not valid:
            return DataSufficiency.PARTIAL, notes + ["humidity unavailable"]
        avg = sum(valid) / len(valid)
        if avg >= 70.0:
            notes.append(f"high average humidity ({avg:.0f}%)")
        return sufficiency, notes


class ExtremeColdRule:
    hazard_type = "extreme_cold"
    version = "1.0.0"
    required_daily_fields = ("temperature_2m_min",)
    required_hourly_fields: tuple[str, ...] = ()

    def __init__(self, thresholds: ColdThresholds | None = None):
        self.t = thresholds or ColdThresholds()

    def evaluate(self, ctx: RuleContext) -> RuleResult:
        tmin_list = ctx.daily.get("temperature_2m_min")
        if tmin_list is None or not tmin_list:
            return RuleResult(
                triggered=False,
                data_sufficiency=DataSufficiency.INSUFFICIENT,
                notes=("missing daily min temperature",),
            )

        valid_tmin = [v for v in tmin_list if v is not None]
        if not valid_tmin:
            return RuleResult(
                triggered=False,
                data_sufficiency=DataSufficiency.INSUFFICIENT,
                notes=("all daily min temperature values are null",),
            )

        coldest = min(valid_tmin)
        coldest_idx = valid_tmin.index(coldest)
        coldest_date = (
            ctx.daily_times[coldest_idx] if coldest_idx < len(ctx.daily_times) else ""
        )

        severity = self._classify(coldest)
        if severity is None:
            return RuleResult(triggered=False)

        evidence = [
            Evidence(
                field="temperature_2m_min",
                value=coldest,
                unit="degC",
                timestamp=coldest_date,
                source=ctx.run.provider,
                threshold=self._threshold_for(severity),
                exceeded=True,
            )
        ]

        wind_list = ctx.hourly.get("wind_speed_10m")
        sufficiency = DataSufficiency.SUFFICIENT
        notes: list[str] = []

        if wind_list:
            valid_wind = [v for v in wind_list if v is not None]
            if valid_wind:
                peak_wind = max(valid_wind)
                if peak_wind >= 20.0 and coldest <= self.t.advisory_min:
                    wind_chill = coldest - (0.01 * peak_wind)
                    if wind_chill <= self.t.wind_chill_warning:
                        severity = self._escalate(severity, 1)
                        notes.append(
                            f"wind chill {wind_chill:.1f}C at {peak_wind:.0f} km/h"
                        )
                    elif wind_chill <= self.t.wind_chill_advisory:
                        notes.append(f"wind chill {wind_chill:.1f}C")
            else:
                sufficiency = DataSufficiency.PARTIAL
                notes.append("wind speed unavailable")
        else:
            sufficiency = DataSufficiency.PARTIAL
            notes.append("wind speed unavailable")

        return RuleResult(
            triggered=True,
            severity=severity,
            evidence=tuple(evidence),
            data_sufficiency=sufficiency,
            notes=tuple(notes),
        )

    def _classify(self, tmin: float) -> Severity | None:
        if tmin <= self.t.severe_min:
            return Severity.SEVERE
        if tmin <= self.t.warning_min:
            return Severity.WARNING
        if tmin <= self.t.advisory_min:
            return Severity.ADVISORY
        return None

    def _threshold_for(self, severity: Severity) -> float:
        return {
            Severity.ADVISORY: self.t.advisory_min,
            Severity.WARNING: self.t.warning_min,
            Severity.SEVERE: self.t.severe_min,
            Severity.EXTREME: self.t.severe_min,
        }[severity]

    def _escalate(self, severity: Severity, levels: int) -> Severity:
        order = [Severity.ADVISORY, Severity.WARNING, Severity.SEVERE, Severity.EXTREME]
        idx = min(order.index(severity) + levels, len(order) - 1)
        return order[idx]
