"""Replay frozen scenarios through the analyst and score its decisions.

The same scenarios and screening rules as the rules-only baseline, but each signal
is judged by the real analyst through ``LLMGateway``. Nothing here needs a database:
events and model calls are kept in memory and the scenarios carry no alert history.
Run it by hand against a configured provider; the model is what is being measured.
"""

import argparse
import asyncio
import json
import statistics
from collections import Counter
from pathlib import Path
from typing import Any, cast

import httpx
import yaml
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from ews.alerts.service import Screened
from ews.analyst.agent import PROMPT_VERSION, Analysis, analyse
from ews.analyst.assessment import decision_of
from ews.analyst.tools import Toolbox
from ews.core.settings import get_settings
from ews.cycles.events import RunRecorder
from ews.districts.models import District
from ews.districts.registry import packaged_districts
from ews.evals.runner import (
    DEFAULT_SCENARIOS,
    DistrictScenario,
    ScenarioSet,
    _screen_source,
    evaluate,
)
from ews.llm.gateway import CallOutcome, LLMCall, LLMGateway
from ews.screening.rules import Level
from ews.screening.thresholds import load_rules

Key = tuple[str, str, str]


class _MemoryRecorder(RunRecorder):
    """Keeps a run's events and model calls in memory instead of the database."""

    def __init__(self) -> None:
        self.events: list[tuple[str, dict[str, Any]]] = []
        self.calls: list[tuple[LLMCall, CallOutcome]] = []

    async def emit(self, event_type: Any, **payload: Any) -> None:
        self.events.append((event_type, payload))

    def llm_calls(self, node: str, district_id: str) -> Any:  # noqa: ARG002
        async def record(call: LLMCall, outcome: CallOutcome) -> None:
            self.calls.append((call, outcome))

        return record


class _NoAlertHistory:
    """Stands in for the session: scenarios have no stored alerts to read."""

    async def scalars(self, _statement: object) -> list[object]:
        return []


class AgentEvalReport(BaseModel):
    """The analyst's decisions on a scenario set, beside the rules baseline's."""

    system: str = "analyst"
    provider: str | None
    model: str | None
    prompt_version: str = PROMPT_VERSION
    scenario_set: str
    scenarios_sha256: str
    rules_sha256: str
    signals: int
    # How each analysis ended; anything but "assessed" leaves the rule-based
    # alert standing, as in a cycle
    outcomes: dict[str, int]
    # What the analyst did with the signals it assessed
    decisions: dict[str, int]
    # Scored on the alerts that would stand: assessed and upheld, or fallen back
    expected_hazards: int
    predicted_hazards: int
    true_positives: int
    false_positives: int
    false_negatives: int
    correct_severities: int
    hazard_precision: float | None
    hazard_recall: float | None
    severity_accuracy: float | None
    # Share of hazard/severity outcomes the analyst changed from the baseline's
    changed_from_baseline: float | None
    baseline_hazard_precision: float | None
    baseline_hazard_recall: float | None
    baseline_severity_accuracy: float | None
    model_calls: int
    # Calls the provider answered with output that passed validation
    valid_output_rate: float | None
    tool_calls: int
    tool_call_validity: float | None
    calls_per_signal: float | None
    mean_latency_ms: float | None
    max_latency_ms: int | None


def _district(district: DistrictScenario) -> District:
    rows = {row["id"]: row for row in packaged_districts()}
    if district.id not in rows:
        raise ValueError(f"Scenario district {district.id} is not in the registry")
    row = rows[district.id]
    return District(
        id=row["id"],
        name_en=row["name_en"],
        name_ur=row["name_ur"],
        province=district.province,
        lat=row["lat"],
        lon=row["lon"],
        feature_id=row["feature_id"],
    )


def _ratio(part: float, whole: float) -> float | None:
    return part / whole if whole else None


async def evaluate_agent(
    path: Path,
    gateway: LLMGateway,
    *,
    max_steps: int,
    time_budget_seconds: float,
) -> AgentEvalReport:
    """Have the analyst judge every signal in ``path`` and score what stands."""
    scenario_bytes = path.read_bytes()
    scenario_set = ScenarioSet.model_validate(yaml.safe_load(scenario_bytes))
    rules = load_rules()
    baseline = evaluate(path)

    expected: dict[Key, Level] = {}
    baseline_predicted: dict[Key, Level] = {}
    predicted: dict[Key, Level] = {}
    outcomes: Counter[str] = Counter()
    decisions: Counter[str] = Counter()
    recorder = _MemoryRecorder()
    latencies: list[int] = []
    signals = 0

    for scenario in scenario_set.scenarios:
        districts = {d.id: _district(d) for d in scenario.districts}
        screenings: list[Screened] = []
        for district in scenario.districts:
            for outcome in district.expected:
                expected[(scenario.id, district.id, outcome.hazard)] = outcome.severity
            for source, payload in district.source_payloads.items():
                days, found = _screen_source(source, payload, district.province, rules)
                screenings.append(
                    Screened(district.id, len(screenings) + 1, days, found, frozenset())
                )
        session = cast(AsyncSession, _NoAlertHistory())
        for screened in screenings:
            for signal in screened.signals:
                signals += 1
                key = (scenario.id, screened.district_id, signal.hazard)
                baseline_predicted[key] = signal.level
                calls_before = len(recorder.calls)
                analysis: Analysis = await analyse(
                    gateway,
                    Toolbox(session, districts, screenings, screened.district_id),
                    districts[screened.district_id],
                    signal,
                    (screened.days[0].date, screened.days[-1].date),
                    recorder,
                    max_steps=max_steps,
                    time_budget_seconds=time_budget_seconds,
                )
                outcomes[analysis.outcome] += 1
                latencies.append(
                    sum(call.latency_ms for call, _ in recorder.calls[calls_before:])
                )
                assessment = analysis.assessment
                if assessment is None:
                    predicted[key] = signal.level
                    continue
                decisions[decision_of(signal, assessment)] += 1
                if assessment.supported:
                    predicted[key] = assessment.severity

    matched = set(expected) & set(predicted)
    correct = sum(expected[key] == predicted[key] for key in matched)
    changed = sum(
        predicted.get(key) != level for key, level in baseline_predicted.items()
    )
    results = [payload for kind, payload in recorder.events if kind == "tool_result"]
    ok_calls = sum(outcome == "ok" for _, outcome in recorder.calls)

    return AgentEvalReport(
        # What actually served the calls, which can differ from the configured
        # model, or from the provider when the fallback took over
        provider=recorder.calls[0][0].provider if recorder.calls else None,
        model=recorder.calls[0][0].model if recorder.calls else None,
        scenario_set=scenario_set.version,
        scenarios_sha256=baseline.scenarios_sha256,
        rules_sha256=baseline.rules_sha256,
        signals=signals,
        outcomes=dict(outcomes),
        decisions=dict(decisions),
        expected_hazards=len(expected),
        predicted_hazards=len(predicted),
        true_positives=len(matched),
        false_positives=len(set(predicted) - set(expected)),
        false_negatives=len(set(expected) - set(predicted)),
        correct_severities=correct,
        hazard_precision=_ratio(len(matched), len(predicted)),
        hazard_recall=_ratio(len(matched), len(expected)),
        severity_accuracy=_ratio(correct, len(matched)),
        changed_from_baseline=_ratio(changed, len(baseline_predicted)),
        baseline_hazard_precision=baseline.hazard_precision,
        baseline_hazard_recall=baseline.hazard_recall,
        baseline_severity_accuracy=baseline.severity_accuracy,
        model_calls=len(recorder.calls),
        valid_output_rate=_ratio(ok_calls, len(recorder.calls)),
        tool_calls=len(results),
        tool_call_validity=_ratio(sum(r["ok"] for r in results), len(results)),
        calls_per_signal=_ratio(len(recorder.calls), signals),
        mean_latency_ms=statistics.fmean(latencies) if latencies else None,
        max_latency_ms=max(latencies, default=None),
    )


async def _run(args: argparse.Namespace) -> AgentEvalReport:
    settings = get_settings()
    async with httpx.AsyncClient() as http:
        gateway = LLMGateway.from_settings(settings, http)
        availability = await gateway.availability(settings.health_check_timeout_seconds)
        if not availability.available:
            raise SystemExit(f"Model unavailable: {availability.message}")
        return await evaluate_agent(
            args.scenarios,
            gateway,
            max_steps=settings.analyst_max_steps,
            time_budget_seconds=settings.analyst_time_budget_seconds,
        )


def main() -> None:
    """Run the analyst over the scenarios and optionally save the JSON report."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenarios", type=Path, default=DEFAULT_SCENARIOS)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    rendered = json.dumps(asyncio.run(_run(args)).model_dump(), indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered, encoding="utf-8")
    print(rendered, end="")


if __name__ == "__main__":
    main()
