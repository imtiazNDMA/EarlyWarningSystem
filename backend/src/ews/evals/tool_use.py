"""Score how the analyst investigated each signal, not only what it decided.

A correct decision can come from the wrong reasoning, so this looks at the tool
path: whether the tools a scenario declares as required were called, how many
turns the analysis took, whether any call was invalid, and whether it ran out of
steps or time. Run it by hand against a configured provider; the model is what is
measured.
"""

import argparse
import asyncio
import json
from pathlib import Path

import httpx
from pydantic import BaseModel

from ews.analyst.agent import PROMPT_VERSION
from ews.core.settings import get_settings
from ews.evals.agent import replay
from ews.evals.runner import DEFAULT_SCENARIOS
from ews.llm.gateway import LLMGateway


class Shortfall(BaseModel):
    """A decision reached without every tool the scenario requires."""

    scenario: str
    district: str
    hazard: str
    missing: list[str]
    decision: str
    # Whether the alert that would stand has the expected severity
    correct: bool


class ToolUseReport(BaseModel):
    """How the analyst investigated the signals of a scenario set."""

    system: str = "analyst-tool-use"
    provider: str | None
    model: str | None
    prompt_version: str = PROMPT_VERSION
    scenario_set: str
    scenarios_sha256: str
    rules_sha256: str
    signals: int
    # Signals whose scenario declares required tools, and the tool calls those need
    signals_with_requirements: int
    required_tools: int
    required_tools_called: int
    required_tool_rate: float | None
    tool_calls: int
    invalid_tool_calls: int
    mean_steps: float | None
    max_steps: int | None
    # Analyses that ended on the step or time limit and left the rule-based alert
    budget_exhausted: int
    budget_exhaustion_rate: float | None
    # Decisions made without every required tool, correct or not
    decisions_without_required_tools: list[Shortfall]


async def evaluate_tool_use(
    path: Path,
    gateway: LLMGateway,
    *,
    max_steps: int,
    time_budget_seconds: float,
) -> ToolUseReport:
    """Have the analyst judge every signal in ``path`` and score its tool use."""
    run = await replay(
        path, gateway, max_steps=max_steps, time_budget_seconds=time_budget_seconds
    )
    expected = {
        (scenario.id, district.id, outcome.hazard): outcome
        for scenario in run.scenarios.scenarios
        for district in scenario.districts
        for outcome in district.expected
    }
    with_requirements = needed = called = 0
    shortfalls: list[Shortfall] = []
    for judgement in run.judgements:
        outcome = expected.get(judgement.key)
        if outcome is None or not outcome.required_tools:
            continue
        with_requirements += 1
        used = {tool for tool, ok in judgement.tools if ok}
        missing = [tool for tool in outcome.required_tools if tool not in used]
        needed += len(outcome.required_tools)
        called += len(outcome.required_tools) - len(missing)
        standing = judgement.standing
        if missing and judgement.decision is not None:
            shortfalls.append(
                Shortfall(
                    scenario=judgement.scenario_id,
                    district=judgement.district_id,
                    hazard=judgement.signal.hazard,
                    missing=missing,
                    decision=judgement.decision,
                    correct=standing is not None and standing[0] == outcome.severity,
                )
            )

    signals = len(run.judgements)
    exhausted = sum(j.outcome in ("step_limit", "time_budget") for j in run.judgements)
    first = run.recorder.calls[0][0] if run.recorder.calls else None
    return ToolUseReport(
        provider=first.provider if first else None,
        model=first.model if first else None,
        scenario_set=run.scenarios.version,
        scenarios_sha256=run.baseline.scenarios_sha256,
        rules_sha256=run.baseline.rules_sha256,
        signals=signals,
        signals_with_requirements=with_requirements,
        required_tools=needed,
        required_tools_called=called,
        required_tool_rate=called / needed if needed else None,
        tool_calls=sum(len(j.tools) for j in run.judgements),
        invalid_tool_calls=sum(not ok for j in run.judgements for _, ok in j.tools),
        mean_steps=sum(j.turns for j in run.judgements) / signals if signals else None,
        max_steps=max((j.turns for j in run.judgements), default=None),
        budget_exhausted=exhausted,
        budget_exhaustion_rate=exhausted / signals if signals else None,
        decisions_without_required_tools=shortfalls,
    )


async def _run(args: argparse.Namespace) -> ToolUseReport:
    settings = get_settings()
    async with httpx.AsyncClient() as http:
        gateway = LLMGateway.from_settings(settings, http)
        availability = await gateway.availability(settings.health_check_timeout_seconds)
        if not availability.available:
            raise SystemExit(f"Model unavailable: {availability.message}")
        return await evaluate_tool_use(
            args.scenarios,
            gateway,
            max_steps=settings.analyst_max_steps,
            time_budget_seconds=settings.analyst_time_budget_seconds,
        )


def main() -> None:
    """Run the tool-use eval and optionally save the JSON report."""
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
