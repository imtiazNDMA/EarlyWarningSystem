"""The agent eval scores the analyst's decisions on the frozen scenarios."""

import json
from collections.abc import Callable
from typing import Any

import httpx

from ews.core.settings import Settings
from ews.evals.agent import AgentEvalReport, evaluate_agent
from ews.evals.runner import DEFAULT_SCENARIOS, evaluate
from ews.llm.gateway import LLMGateway
from tests.conftest import model_turn, tool_call

Reply = Callable[[dict[str, Any]], httpx.Response]


def judging(**overrides: Any) -> Reply:
    """A model that submits, for each signal in the brief, its own assessment."""

    def reply(brief: dict[str, Any]) -> httpx.Response:
        signal = brief["signal"]
        assessment = {
            "supported": True,
            "severity": signal["level"],
            "urgency": "immediate",
            "certainty": "possible",
            "onset": signal["onset"],
            "expires": signal["expires"],
            "reasoning": "The values are over the threshold.",
            "evidence": [f"{signal['metric']} {signal['peak_value']}"],
            **overrides,
        }
        turn = model_turn(tool_call("submit_assessment", **assessment))
        return httpx.Response(200, json=turn)

    return reply


def gateway_answering(reply: Reply) -> LLMGateway:
    def handle(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        brief = json.loads(
            next(m for m in body["messages"] if m["role"] == "user")["content"]
        )
        return reply(brief)

    http = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    return LLMGateway.from_settings(Settings(_env_file=None), http)


async def scored(reply: Reply) -> AgentEvalReport:
    return await evaluate_agent(
        DEFAULT_SCENARIOS,
        gateway_answering(reply),
        max_steps=3,
        time_budget_seconds=30,
    )


class TestAgentEval:
    async def test_an_analyst_that_confirms_everything_matches_the_baseline(
        self,
    ) -> None:
        baseline = evaluate(DEFAULT_SCENARIOS)

        report = await scored(judging())

        assert report.signals == baseline.predicted_hazards
        assert report.outcomes == {"assessed": report.signals}
        assert report.decisions == {"confirm": report.signals}
        assert report.changed_from_baseline == 0.0
        assert report.hazard_precision == baseline.hazard_precision
        assert report.hazard_recall == baseline.hazard_recall
        assert report.severity_accuracy == baseline.severity_accuracy
        assert report.scenarios_sha256 == baseline.scenarios_sha256
        assert report.rules_sha256 == baseline.rules_sha256
        assert (report.provider, report.model) == ("lm_studio", "qwen-test")
        assert report.model_calls == report.signals
        assert report.valid_output_rate == 1.0
        assert report.calls_per_signal == 1.0
        # No tools were used, so there is nothing to score
        assert (report.tool_calls, report.tool_call_validity) == (0, None)

    async def test_dismissing_every_signal_loses_every_hazard(self) -> None:
        report = await scored(judging(supported=False))

        assert report.decisions == {"dismiss": report.signals}
        assert report.predicted_hazards == 0
        assert report.hazard_recall == 0.0
        assert report.hazard_precision is None
        assert report.changed_from_baseline == 1.0

    async def test_a_lower_severity_costs_severity_accuracy_not_recall(self) -> None:
        report = await scored(judging(severity="moderate"))
        baseline = evaluate(DEFAULT_SCENARIOS)

        assert report.hazard_recall == baseline.hazard_recall
        assert report.decisions["downgrade"] > 0
        assert report.severity_accuracy is not None
        assert baseline.severity_accuracy is not None
        assert report.severity_accuracy < baseline.severity_accuracy

    async def test_a_model_that_fails_leaves_the_rule_based_alert_standing(
        self,
    ) -> None:
        report = await scored(lambda _brief: httpx.Response(503, json={}))

        assert report.outcomes == {"model_error": report.signals}
        assert report.decisions == {}
        assert report.changed_from_baseline == 0.0
        assert report.valid_output_rate == 0.0
        assert report.model_calls >= report.signals

    async def test_tool_calls_are_counted_and_scored(self) -> None:
        submit = judging()

        calls = {"n": 0}

        def handle(request: httpx.Request) -> httpx.Response:
            body = json.loads(request.content)
            brief = json.loads(
                next(m for m in body["messages"] if m["role"] == "user")["content"]
            )
            if not any(m["role"] == "tool" for m in body["messages"]):
                calls["n"] += 1
                bad = calls["n"] % 2 == 0
                tool = (
                    tool_call("get_river_level") if bad else tool_call("get_forecast")
                )
                return httpx.Response(200, json=model_turn(tool))
            return submit(brief)

        http = httpx.AsyncClient(transport=httpx.MockTransport(handle))
        gateway = LLMGateway.from_settings(Settings(_env_file=None), http)

        report = await evaluate_agent(
            DEFAULT_SCENARIOS, gateway, max_steps=4, time_budget_seconds=30
        )

        assert report.tool_calls == report.signals
        assert report.tool_call_validity is not None
        assert 0 < report.tool_call_validity < 1
        assert report.calls_per_signal == 2.0
