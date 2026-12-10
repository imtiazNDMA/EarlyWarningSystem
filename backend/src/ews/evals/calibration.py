"""Check whether the analyst's stated certainty means anything.

Every assessment says ``likely`` or ``possible``. If reviewers are shown that
word it should predict accuracy: ``likely`` assessments should be right more often
than ``possible`` ones. This replays the scenarios and groups the analyst's
decision and severity accuracy by the certainty it claimed. Run it by hand
against a configured provider; the model is what is measured.
"""

import argparse
import asyncio
import json
from pathlib import Path
from typing import get_args

import httpx
from pydantic import BaseModel

from ews.alerts.lifecycle import Certainty
from ews.analyst.agent import PROMPT_VERSION
from ews.core.settings import get_settings
from ews.evals.agent import replay
from ews.evals.runner import DEFAULT_SCENARIOS
from ews.llm.gateway import LLMGateway
from ews.screening.rules import LEVELS

# Least to most certain, the order accuracy should rise in
ORDER: list[Certainty] = ["possible", "likely"]
# Below this many assessments a level's accuracy says little
MIN_SAMPLE = 5


class CertaintyBand(BaseModel):
    """Accuracy of the assessments that claimed one certainty."""

    certainty: str
    assessments: int
    correct_decisions: int
    correct_severities: int
    decision_accuracy: float | None
    severity_accuracy: float | None
    # Set when this level is less accurate than the one below it
    flagged: str | None = None


class CalibrationReport(BaseModel):
    """Whether assessments marked more certain are right more often."""

    system: str = "analyst-calibration"
    provider: str | None
    model: str | None
    prompt_version: str = PROMPT_VERSION
    scenario_set: str
    scenarios_sha256: str
    signals: int
    # Signals with no assessment (the analysis failed), so no certainty to judge
    unassessed: int
    bands: list[CertaintyBand]
    # tracks | does_not_track | inconclusive
    verdict: str
    finding: str


def _expected_decision(signal_level: str, expected: str | None) -> str:
    if expected is None:
        return "dismiss"
    if expected == signal_level:
        return "confirm"
    return (
        "downgrade"
        if LEVELS.index(expected) < LEVELS.index(signal_level)
        else "upgrade"
    )


def _verdict(bands: list[CertaintyBand]) -> tuple[str, str]:
    """Judge the bands, least certain first, and say what to change if it fails."""
    thin = [b.certainty for b in bands if b.assessments < MIN_SAMPLE]
    if len(bands) < 2 or thin:
        what = ", ".join(thin) if thin else "a second certainty level"
        return (
            "inconclusive",
            f"Not enough assessments to compare certainty levels (need {MIN_SAMPLE} "
            f"each; short of: {what}). Add scenarios or run a larger set.",
        )
    flagged = [b for b in bands if b.flagged]
    if not flagged:
        return (
            "tracks",
            "Accuracy rises with certainty, so showing it to reviewers is justified.",
        )
    names = ", ".join(b.certainty for b in flagged)
    return (
        "does_not_track",
        f"Certainty does not predict accuracy: '{names}' is no more accurate than "
        "the less certain level. Either change the prompt to say when each level "
        "applies, or stop showing certainty to reviewers until it does.",
    )


async def evaluate_calibration(
    path: Path,
    gateway: LLMGateway,
    *,
    max_steps: int,
    time_budget_seconds: float,
) -> CalibrationReport:
    """Have the analyst judge every signal in ``path`` and score by certainty."""
    run = await replay(
        path, gateway, max_steps=max_steps, time_budget_seconds=time_budget_seconds
    )
    expected = {
        (scenario.id, district.id, outcome.hazard): outcome.severity
        for scenario in run.scenarios.scenarios
        for district in scenario.districts
        for outcome in district.expected
    }
    tally = {c: [0, 0, 0] for c in get_args(Certainty)}
    unassessed = 0
    for judgement in run.judgements:
        if judgement.assessment is None:
            unassessed += 1
            continue
        want = expected.get(judgement.key)
        standing = judgement.standing
        row = tally[judgement.assessment.certainty]
        row[0] += 1
        row[1] += judgement.decision == _expected_decision(judgement.signal.level, want)
        row[2] += (standing[0] if standing else None) == want

    bands: list[CertaintyBand] = []
    for certainty in ORDER:
        total, decisions, severities = tally[certainty]
        band = CertaintyBand(
            certainty=certainty,
            assessments=total,
            correct_decisions=decisions,
            correct_severities=severities,
            decision_accuracy=decisions / total if total else None,
            severity_accuracy=severities / total if total else None,
        )
        # Only levels with enough assessments are compared
        below = next((b for b in reversed(bands) if b.assessments >= MIN_SAMPLE), None)
        if below and total >= MIN_SAMPLE:
            for name in ("decision_accuracy", "severity_accuracy"):
                if getattr(band, name) <= getattr(below, name):
                    band.flagged = (
                        f"{name} {getattr(band, name):.2f} is not above "
                        f"'{below.certainty}' at {getattr(below, name):.2f}"
                    )
                    break
        bands.append(band)

    verdict, finding = _verdict(bands)
    first = run.recorder.calls[0][0] if run.recorder.calls else None
    return CalibrationReport(
        provider=first.provider if first else None,
        model=first.model if first else None,
        scenario_set=run.scenarios.version,
        scenarios_sha256=run.baseline.scenarios_sha256,
        signals=len(run.judgements),
        unassessed=unassessed,
        bands=bands,
        verdict=verdict,
        finding=finding,
    )


async def _run(args: argparse.Namespace) -> CalibrationReport:
    settings = get_settings()
    async with httpx.AsyncClient() as http:
        gateway = LLMGateway.from_settings(settings, http)
        availability = await gateway.availability(settings.health_check_timeout_seconds)
        if not availability.available:
            raise SystemExit(f"Model unavailable: {availability.message}")
        return await evaluate_calibration(
            args.scenarios,
            gateway,
            max_steps=settings.analyst_max_steps,
            time_budget_seconds=settings.analyst_time_budget_seconds,
        )


def main() -> None:
    """Run the calibration eval and optionally save the JSON report."""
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
