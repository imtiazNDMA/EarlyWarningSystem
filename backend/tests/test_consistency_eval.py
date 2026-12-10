"""The consistency eval measures whether repeated runs agree."""

import json
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from ews.core.settings import Settings
from ews.evals.consistency import ConsistencyReport, evaluate_consistency
from ews.evals.runner import DEFAULT_SCENARIOS
from ews.llm.gateway import LLMGateway
from tests.conftest import model_turn, tool_call

# (signal, which repeat this is, from 0) -> (supported, severity)
Answer = Callable[[dict[str, Any], int], tuple[bool, str]]

SIGNALS = 14  # in the baseline set; the model is asked once per signal per run


def gateway_for(answer: Answer) -> LLMGateway:
    """A model whose answer depends on which repeat of the scenario set it is."""
    asked = 0

    def handle(request: httpx.Request) -> httpx.Response:
        nonlocal asked
        messages = json.loads(request.content)["messages"]
        brief = json.loads(next(m for m in messages if m["role"] == "user")["content"])
        signal = brief["signal"]
        repeat = asked // SIGNALS
        asked += 1
        supported, severity = answer(signal, repeat)
        return httpx.Response(
            200,
            json=model_turn(
                tool_call(
                    "submit_assessment",
                    supported=supported,
                    severity=severity,
                    urgency="immediate",
                    certainty="possible",
                    onset=signal["onset"],
                    expires=signal["expires"],
                    reasoning="The values are over the threshold.",
                    evidence=[f"{signal['metric']} {signal['peak_value']}"],
                )
            ),
        )

    http = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    return LLMGateway.from_settings(Settings(_env_file=None), http)


async def scored(answer: Answer, repeats: int = 4) -> ConsistencyReport:
    return await evaluate_consistency(
        DEFAULT_SCENARIOS,
        gateway_for(answer),
        repeats=repeats,
        max_steps=3,
        time_budget_seconds=30,
    )


class TestConsistencyEval:
    async def test_an_analyst_that_never_changes_its_mind_agrees_fully(self) -> None:
        report = await scored(lambda s, _n: (True, s["level"]))

        assert report.decision_agreement == 1.0
        assert report.severity_agreement == 1.0
        assert report.unsteady == []
        assert (report.repeats, report.signals) == (4, 14)
        assert (report.provider, report.model) == ("lm_studio", "qwen-test")

    async def test_a_signal_dismissed_on_some_runs_lowers_decision_agreement(
        self,
    ) -> None:
        # Every signal is dismissed on the last repeat only: 3 of 4 agree
        report = await scored(lambda s, n: (n != 3, s["level"]))

        assert report.decision_agreement == pytest.approx(0.75)
        assert report.severity_agreement == pytest.approx(0.75)
        # 0.75 is below the committed 0.8, so every scenario is listed
        assert len(report.unsteady) == len(report.scenarios)

    async def test_flip_flopping_severity_is_listed_by_scenario_name(self) -> None:
        def answer(signal: dict[str, Any], nth: int) -> tuple[bool, str]:
            if signal["hazard"] == "strong_wind" and nth % 2:
                return True, "moderate" if signal["level"] != "moderate" else "severe"
            return True, signal["level"]

        report = await scored(answer)

        assert report.decision_agreement == 1.0
        assert report.severity_agreement is not None
        assert report.severity_agreement < 1.0
        assert report.unsteady == ["extreme-wind-boundary"]

    async def test_a_single_run_has_nothing_to_agree_with(self) -> None:
        with pytest.raises(ValueError, match="at least 2"):
            await scored(lambda s, _n: (True, s["level"]), repeats=1)
