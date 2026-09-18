"""Deterministic hazard engine.

Runs all registered rules against a ForecastRun and produces
typed, evidence-backed HazardFinding objects.

Safety invariants:
- Rules are pure functions (no I/O, no network, no DB).
- Same input + same rule version = byte-identical finding.
- Missing data -> insufficient_data, never a false negative.
- Ensemble spread affects certainty only, never triggers/suppresses.
- Lead time affects urgency + certainty only, never triggers/suppresses.
"""

import hashlib
import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from domain.forecast import ForecastRun
from domain.hazard import (
    Certainty,
    DataSufficiency,
    Evidence,
    HazardFinding,
    HazardType,
    Severity,
    Urgency,
)
from hazards.base import HazardRule, RuleContext, RuleResult
from hazards.config import HazardConfig
from hazards.lead_time import LeadTimePolicy


class HazardEngine:
    """Runs all registered rules and produces deterministic findings."""

    def __init__(
        self,
        rules: list[HazardRule] | None = None,
        config: HazardConfig | None = None,
        lead_time_policy: LeadTimePolicy | None = None,
    ):
        self.config = config or HazardConfig()
        self.lead_time_policy = lead_time_policy or LeadTimePolicy()
        self.rules = rules if rules is not None else []

    def register(self, rule: HazardRule) -> None:
        self.rules.append(rule)

    def evaluate(self, run: ForecastRun, now: datetime) -> list[HazardFinding]:
        dates = run.payload.get("daily", {}).get("time", [])
        if dates:
            return [
                finding
                for day_index in range(len(dates))
                for finding in self.evaluate_for_day(run, day_index, now)
            ]

        context = RuleContext(
            run=run,
            location=run.location,
            now=now,
            lead_time_hours=0.0,
            ensemble=run.corroboration,
        )
        findings: list[HazardFinding] = []
        for rule in self.rules:
            if not self._supports(rule, context):
                continue
            result = rule.evaluate(context)
            if result.triggered and result.severity is not None:
                finding = self._build_finding(rule, context, result)
                findings.append(finding)
        return findings

    def evaluate_for_day(
        self, run: ForecastRun, day_index: int, now: datetime
    ) -> list[HazardFinding]:
        """Evaluate rules for a specific forecast day (0-indexed)."""
        windowed_run, window_start, window_end = self._slice_day(run, day_index)
        lead_time_hours = max(
            0.0,
            (window_start.astimezone(UTC) - now.astimezone(UTC)).total_seconds()
            / 3600.0,
        )
        context = RuleContext(
            run=windowed_run,
            location=run.location,
            now=now,
            lead_time_hours=lead_time_hours,
            ensemble=run.corroboration,
            window_start=window_start,
            window_end=window_end,
        )
        findings: list[HazardFinding] = []
        for rule in self.rules:
            if not self._supports(rule, context):
                continue
            result = rule.evaluate(context)
            if result.triggered and result.severity is not None:
                finding = self._build_finding(rule, context, result)
                findings.append(finding)
        return findings

    def _build_finding(
        self,
        rule: HazardRule,
        context: RuleContext,
        result: RuleResult,
    ) -> HazardFinding:
        severity = result.severity
        certainty = self._compute_certainty(context, result)
        urgency = self.lead_time_policy.urgency_for(context.lead_time_hours)
        certainty = self.lead_time_policy.cap_certainty(
            context.lead_time_hours, certainty
        )

        onset, expiry = self._finding_window(context, result)

        ensemble_spread = None
        model_agreement = None
        if context.ensemble is not None:
            spread = context.ensemble.spread_summary("temperature_2m")
            ensemble_spread = spread.get("spread", 0.0)
            member_count = spread.get("member_count", 0)
            if member_count > 0:
                model_agreement = min(1.0, 1.0 - (ensemble_spread / 10.0))

        fingerprint = self._fingerprint(rule, context, result)
        finding_id = f"haz_{rule.hazard_type}_{fingerprint[:12]}"

        return HazardFinding(
            finding_id=finding_id,
            hazard_type=HazardType(rule.hazard_type),
            severity=severity,
            certainty=certainty,
            urgency=urgency,
            location=context.location,
            onset=onset,
            expiry=expiry,
            lead_time_hours=context.lead_time_hours,
            evidence=result.evidence,
            rule_version=rule.version,
            data_sufficiency=result.data_sufficiency,
            ensemble_spread=ensemble_spread,
            model_agreement=model_agreement,
            fingerprint=fingerprint,
        )

    @staticmethod
    def _slice_day(
        run: ForecastRun, day_index: int
    ) -> tuple[ForecastRun, datetime, datetime]:
        daily = run.payload.get("daily", {})
        dates = daily.get("time", [])
        if day_index < 0 or day_index >= len(dates):
            raise IndexError("forecast day index out of range")

        day = datetime.fromisoformat(dates[day_index])
        window_start = day.replace(tzinfo=ZoneInfo(run.location.timezone))
        window_end = window_start + timedelta(days=1)
        sliced_daily = {
            key: [values[day_index]]
            for key, values in daily.items()
            if isinstance(values, list) and day_index < len(values)
        }
        hourly = run.payload.get("hourly", {})
        hourly_times = hourly.get("time", [])
        indexes = [
            index
            for index, value in enumerate(hourly_times)
            if isinstance(value, str) and value.startswith(dates[day_index])
        ]
        sliced_hourly = {
            key: [values[index] for index in indexes if index < len(values)]
            for key, values in hourly.items()
            if isinstance(values, list)
        }
        payload = dict(run.payload)
        payload["daily"] = sliced_daily
        payload["hourly"] = sliced_hourly
        return replace(run, payload=payload), window_start, window_end

    @staticmethod
    def _finding_window(
        context: RuleContext, result: RuleResult
    ) -> tuple[datetime, datetime]:
        timestamps = []
        for evidence in result.evidence:
            if evidence.timestamp:
                parsed = datetime.fromisoformat(evidence.timestamp)
                if parsed.tzinfo is None:
                    timezone = (
                        context.window_start.tzinfo
                        if context.window_start is not None
                        else context.now.tzinfo or UTC
                    )
                    parsed = parsed.replace(tzinfo=timezone)
                timestamps.append(parsed)
        if timestamps:
            onset = min(timestamps)
            expiry = max(timestamps)
            if expiry == onset:
                duration = 1 if "T" in result.evidence[0].timestamp else 24
                expiry = onset + timedelta(hours=duration)
            return onset, expiry
        if context.window_start is not None and context.window_end is not None:
            return context.window_start, context.window_end
        return context.now, context.now

    @staticmethod
    def _supports(rule: HazardRule, context: RuleContext) -> bool:
        required_daily = getattr(rule, "required_daily_fields", ())
        required_hourly = getattr(rule, "required_hourly_fields", ())
        return all(field in context.daily for field in required_daily) and all(
            field in context.hourly for field in required_hourly
        )

    def _compute_certainty(
        self, context: RuleContext, result: RuleResult
    ) -> Certainty:
        base = Certainty.HIGH
        if result.data_sufficiency == DataSufficiency.PARTIAL:
            base = Certainty.MODERATE
        elif result.data_sufficiency == DataSufficiency.INSUFFICIENT:
            base = Certainty.LOW

        if context.ensemble is not None:
            spread = context.ensemble.spread_summary("temperature_2m")
            spread_val = spread.get("spread", 0.0)
            if spread_val > 5.0:
                base = base.demote(1)
        return base

    def _fingerprint(
        self, rule: HazardRule, context: RuleContext, result: RuleResult
    ) -> str:
        canonical = {
            "rule": rule.hazard_type,
            "version": rule.version,
            "location": {
                "lat": context.location.latitude,
                "lon": context.location.longitude,
            },
            "lead_time_hours": context.lead_time_hours,
            "severity": result.severity.value if result.severity else None,
            "evidence": [
                {
                    "field": e.field,
                    "value": e.value,
                    "threshold": e.threshold,
                }
                for e in result.evidence
            ],
            "checksum": context.run.checksum,
        }
        raw = json.dumps(canonical, sort_keys=True, default=str)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def default_engine(config: HazardConfig | None = None) -> HazardEngine:
    """Build the engine with all default rules registered."""
    from hazards.compound import CompoundHazardRule
    from hazards.heat import ExtremeColdRule, ExtremeHeatRule
    from hazards.rain import FlashFloodProxyRule, HeavyRainRule
    from hazards.snow import SnowRule
    from hazards.visibility import FogRule
    from hazards.wind import ThunderstormRule, WindRule

    cfg = config or HazardConfig()
    engine = HazardEngine(config=cfg)
    engine.register(ExtremeHeatRule(cfg.heat))
    engine.register(ExtremeColdRule(cfg.cold))
    engine.register(HeavyRainRule(cfg.rain))
    engine.register(FlashFloodProxyRule(cfg.rain))
    engine.register(WindRule(cfg.wind))
    engine.register(ThunderstormRule(cfg.thunderstorm))
    engine.register(SnowRule(cfg.snow))
    engine.register(FogRule(cfg.fog))
    engine.register(CompoundHazardRule(cfg.compound))
    return engine
