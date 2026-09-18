"""Compound hazard rules for Pakistan.

Detects coincident hazards that amplify risk:
- Heat + high humidity = extreme heat stress
- Cold + wind = extreme cold exposure
- Rain + wind = storm
"""

from domain.hazard import DataSufficiency, Evidence, Severity
from hazards.base import RuleContext, RuleResult
from hazards.config import CompoundThresholds


class CompoundHazardRule:
    hazard_type = "compound"
    version = "1.0.0"
    required_daily_fields: tuple[str, ...] = ()
    required_hourly_fields: tuple[str, ...] = ()

    def __init__(self, thresholds: CompoundThresholds | None = None):
        self.t = thresholds or CompoundThresholds()

    def evaluate(self, ctx: RuleContext) -> RuleResult:
        results: list[RuleResult] = []
        results.append(self._heat_humidity(ctx))
        results.append(self._cold_wind(ctx))
        results.append(self._rain_wind(ctx))

        triggered = [r for r in results if r.triggered]
        if not triggered:
            return RuleResult(triggered=False)

        best = max(triggered, key=lambda r: r.severity.rank if r.severity else 0)
        all_evidence = tuple(e for r in triggered for e in r.evidence)
        all_notes = tuple(n for r in triggered for n in r.notes)

        return RuleResult(
            triggered=True,
            severity=best.severity,
            evidence=all_evidence,
            data_sufficiency=best.data_sufficiency,
            notes=all_notes,
        )

    def _heat_humidity(self, ctx: RuleContext) -> RuleResult:
        tmax_list = ctx.daily.get("temperature_2m_max")
        humidity_list = ctx.hourly.get("relative_humidity_2m")

        if tmax_list is None or humidity_list is None:
            return RuleResult(triggered=False)

        valid_tmax = [v for v in tmax_list if v is not None]
        valid_hum = [v for v in humidity_list if v is not None]

        if not valid_tmax or not valid_hum:
            return RuleResult(triggered=False)

        peak_tmax = max(valid_tmax)
        avg_hum = sum(valid_hum) / len(valid_hum)

        if peak_tmax < 35.0 or avg_hum < self.t.heat_humidity_rh:
            return RuleResult(triggered=False)

        severity = Severity.ADVISORY
        if peak_tmax >= 43.0 and avg_hum >= 80.0:
            severity = Severity.SEVERE
        elif peak_tmax >= 40.0 and avg_hum >= 75.0:
            severity = Severity.WARNING

        peak_idx = valid_tmax.index(peak_tmax)
        peak_date = ctx.daily_times[peak_idx] if peak_idx < len(ctx.daily_times) else ""

        evidence = [
            Evidence(
                field="temperature_2m_max",
                value=peak_tmax,
                unit="degC",
                timestamp=peak_date,
                source=ctx.run.provider,
                threshold=35.0,
                exceeded=True,
            ),
            Evidence(
                field="relative_humidity_2m",
                value=avg_hum,
                unit="%",
                timestamp=peak_date,
                source=ctx.run.provider,
                threshold=self.t.heat_humidity_rh,
                exceeded=True,
            ),
        ]

        return RuleResult(
            triggered=True,
            severity=severity,
            evidence=tuple(evidence),
            data_sufficiency=DataSufficiency.SUFFICIENT,
            notes=(f"compound heat stress: {peak_tmax:.0f}C + {avg_hum:.0f}% RH",),
        )

    def _cold_wind(self, ctx: RuleContext) -> RuleResult:
        tmin_list = ctx.daily.get("temperature_2m_min")
        wind_list = ctx.hourly.get("wind_speed_10m")

        if tmin_list is None or wind_list is None:
            return RuleResult(triggered=False)

        valid_tmin = [v for v in tmin_list if v is not None]
        valid_wind = [v for v in wind_list if v is not None]

        if not valid_tmin or not valid_wind:
            return RuleResult(triggered=False)

        coldest = min(valid_tmin)
        peak_wind = max(valid_wind)

        if coldest > -5.0 or peak_wind < self.t.cold_wind_gust:
            return RuleResult(triggered=False)

        severity = Severity.ADVISORY
        if coldest <= -10.0 and peak_wind >= 50.0:
            severity = Severity.SEVERE
        elif coldest <= -8.0 and peak_wind >= 40.0:
            severity = Severity.WARNING

        coldest_idx = valid_tmin.index(coldest)
        coldest_date = (
            ctx.daily_times[coldest_idx] if coldest_idx < len(ctx.daily_times) else ""
        )

        evidence = [
            Evidence(
                field="temperature_2m_min",
                value=coldest,
                unit="degC",
                timestamp=coldest_date,
                source=ctx.run.provider,
                threshold=-5.0,
                exceeded=True,
            ),
            Evidence(
                field="wind_speed_10m",
                value=peak_wind,
                unit="km/h",
                timestamp=coldest_date,
                source=ctx.run.provider,
                threshold=self.t.cold_wind_gust,
                exceeded=True,
            ),
        ]

        return RuleResult(
            triggered=True,
            severity=severity,
            evidence=tuple(evidence),
            data_sufficiency=DataSufficiency.SUFFICIENT,
            notes=(f"compound cold wind: {coldest:.0f}C + {peak_wind:.0f} km/h",),
        )

    def _rain_wind(self, ctx: RuleContext) -> RuleResult:
        precip_list = ctx.hourly.get("precipitation")
        gust_list = ctx.hourly.get("wind_gusts_10m")

        if precip_list is None or gust_list is None:
            return RuleResult(triggered=False)

        valid_precip = [v for v in precip_list if v is not None]
        valid_gusts = [v for v in gust_list if v is not None]

        if not valid_precip or not valid_gusts:
            return RuleResult(triggered=False)

        peak_precip = max(valid_precip)
        peak_gust = max(valid_gusts)

        if peak_precip < 5.0 or peak_gust < self.t.rain_wind_gust:
            return RuleResult(triggered=False)

        severity = Severity.ADVISORY
        if peak_precip >= 50.0 and peak_gust >= 75.0:
            severity = Severity.SEVERE
        elif peak_precip >= 20.0 and peak_gust >= 50.0:
            severity = Severity.WARNING

        peak_p_idx = valid_precip.index(peak_precip)
        peak_p_time = (
            ctx.hourly_times[peak_p_idx] if peak_p_idx < len(ctx.hourly_times) else ""
        )

        evidence = [
            Evidence(
                field="precipitation",
                value=peak_precip,
                unit="mm/h",
                timestamp=peak_p_time,
                source=ctx.run.provider,
                threshold=5.0,
                exceeded=True,
            ),
            Evidence(
                field="wind_gusts_10m",
                value=peak_gust,
                unit="km/h",
                timestamp=peak_p_time,
                source=ctx.run.provider,
                threshold=self.t.rain_wind_gust,
                exceeded=True,
            ),
        ]

        return RuleResult(
            triggered=True,
            severity=severity,
            evidence=tuple(evidence),
            data_sufficiency=DataSufficiency.SUFFICIENT,
            notes=(
                f"compound storm: {peak_precip:.1f} mm/h + {peak_gust:.0f} km/h gusts",
            ),
        )
