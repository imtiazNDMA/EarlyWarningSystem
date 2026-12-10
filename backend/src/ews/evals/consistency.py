"""Measure whether the analyst gives the same answer when asked again.

The analyst samples at a non-zero temperature, so the same evidence can give
different decisions. This replays every scenario ``repeats`` times and, for each
signal, measures how often the runs agree with the most common answer: on whether
the signal stands or is dismissed, and on the severity that would stand. Run it by
hand against a configured provider; the model is what is measured.
"""

import argparse
import asyncio
import json
from collections import Counter
from collections.abc import Hashable
from pathlib import Path

import httpx
from pydantic import BaseModel

from ews.analyst.agent import PROMPT_VERSION
from ews.core.settings import get_settings
from ews.evals.agent import Judgement, replay
from ews.evals.runner import DEFAULT_SCENARIOS
from ews.llm.gateway import LLMGateway

DEFAULT_REPEATS = 5
# Scenarios whose agreement falls below this are listed for investigation
MIN_AGREEMENT = 0.8


class ScenarioAgreement(BaseModel):
    """How steady the analyst was across the repeated runs of one scenario."""

    scenario: str
    signals: int
    decision_agreement: float
    severity_agreement: float


class ConsistencyReport(BaseModel):
    """Agreement of repeated analyst runs over a scenario set."""

    system: str = "analyst-consistency"
    provider: str | None
    model: str | None
    prompt_version: str = PROMPT_VERSION
    scenario_set: str
    scenarios_sha256: str
    repeats: int
    min_agreement: float
    signals: int
    decision_agreement: float | None
    severity_agreement: float | None
    scenarios: list[ScenarioAgreement]
    # Scenarios below ``min_agreement`` on either measure, least steady first
    unsteady: list[str]


def _agreement(answers: list[Hashable]) -> float:
    """The share of runs that gave the most common answer."""
    return Counter(answers).most_common(1)[0][1] / len(answers)


async def evaluate_consistency(
    path: Path,
    gateway: LLMGateway,
    *,
    repeats: int = DEFAULT_REPEATS,
    min_agreement: float = MIN_AGREEMENT,
    max_steps: int,
    time_budget_seconds: float,
) -> ConsistencyReport:
    """Judge every signal in ``path`` ``repeats`` times and score the agreement."""
    if repeats < 2:
        raise ValueError("repeats must be at least 2 to measure agreement")
    runs = [
        await replay(
            path, gateway, max_steps=max_steps, time_budget_seconds=time_budget_seconds
        )
        for _ in range(repeats)
    ]
    by_signal: dict[tuple[str, str, str], list[Judgement]] = {}
    for run in runs:
        for judgement in run.judgements:
            by_signal.setdefault(judgement.key, []).append(judgement)

    per_scenario: dict[str, list[tuple[float, float]]] = {}
    for (scenario, _district, _hazard), judgements in by_signal.items():
        standing = [j.standing for j in judgements]
        per_scenario.setdefault(scenario, []).append(
            (
                _agreement([s is not None for s in standing]),
                _agreement([s[0] if s else None for s in standing]),
            )
        )

    def mean(values: list[float]) -> float:
        return sum(values) / len(values)

    scenarios = [
        ScenarioAgreement(
            scenario=name,
            signals=len(pairs),
            decision_agreement=mean([d for d, _ in pairs]),
            severity_agreement=mean([s for _, s in pairs]),
        )
        for name, pairs in per_scenario.items()
    ]
    every = [pair for pairs in per_scenario.values() for pair in pairs]
    unsteady = sorted(
        (
            s
            for s in scenarios
            if min(s.decision_agreement, s.severity_agreement) < min_agreement
        ),
        key=lambda s: min(s.decision_agreement, s.severity_agreement),
    )
    first = runs[0].recorder.calls[0][0] if runs[0].recorder.calls else None
    return ConsistencyReport(
        provider=first.provider if first else None,
        model=first.model if first else None,
        scenario_set=runs[0].scenarios.version,
        scenarios_sha256=runs[0].baseline.scenarios_sha256,
        repeats=repeats,
        min_agreement=min_agreement,
        signals=len(every),
        decision_agreement=mean([d for d, _ in every]) if every else None,
        severity_agreement=mean([s for _, s in every]) if every else None,
        scenarios=scenarios,
        unsteady=[s.scenario for s in unsteady],
    )


async def _run(args: argparse.Namespace) -> ConsistencyReport:
    settings = get_settings()
    async with httpx.AsyncClient() as http:
        gateway = LLMGateway.from_settings(settings, http)
        availability = await gateway.availability(settings.health_check_timeout_seconds)
        if not availability.available:
            raise SystemExit(f"Model unavailable: {availability.message}")
        return await evaluate_consistency(
            args.scenarios,
            gateway,
            repeats=args.repeats,
            min_agreement=args.min_agreement,
            max_steps=settings.analyst_max_steps,
            time_budget_seconds=settings.analyst_time_budget_seconds,
        )


def main() -> None:
    """Run the consistency eval and optionally save the JSON report."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenarios", type=Path, default=DEFAULT_SCENARIOS)
    parser.add_argument("--repeats", type=int, default=DEFAULT_REPEATS)
    parser.add_argument("--min-agreement", type=float, default=MIN_AGREEMENT)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    rendered = json.dumps(asyncio.run(_run(args)).model_dump(), indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered, encoding="utf-8")
    print(rendered, end="")


if __name__ == "__main__":
    main()
