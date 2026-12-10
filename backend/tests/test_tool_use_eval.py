"""The tool-use eval scores how the analyst investigated, not only what it decided."""

import json
from collections.abc import Callable
from typing import Any

import httpx

from ews.core.settings import Settings
from ews.evals.runner import DEFAULT_SCENARIOS
from ews.evals.tool_use import ToolUseReport, evaluate_tool_use
from ews.llm.gateway import LLMGateway
from tests.conftest import model_turn, tool_call

Investigate = Callable[[dict[str, Any]], str | None]


def needed(brief: dict[str, Any]) -> str:
    air = brief["signal"]["hazard"] == "poor_air_quality"
    return "get_air_quality" if air else "get_forecast"


def submission(brief: dict[str, Any]) -> dict[str, Any]:
    signal = brief["signal"]
    return model_turn(
        tool_call(
            "submit_assessment",
            supported=True,
            severity=signal["level"],
            urgency="immediate",
            certainty="possible",
            onset=signal["onset"],
            expires=signal["expires"],
            reasoning="The values are over the threshold.",
            evidence=[f"{signal['metric']} {signal['peak_value']}"],
        )
    )


def gateway_for(first_tool: Investigate, *, then_submit: bool = True) -> LLMGateway:
    """A model that calls ``first_tool`` (if any) and then submits an assessment."""

    def handle(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        messages = body["messages"]
        brief = json.loads(next(m for m in messages if m["role"] == "user")["content"])
        name = first_tool(brief)
        if name is not None and not any(m["role"] == "tool" for m in messages):
            return httpx.Response(200, json=model_turn(tool_call(name)))
        if not then_submit:
            return httpx.Response(
                200, json=model_turn(tool_call(name or "get_forecast"))
            )
        return httpx.Response(200, json=submission(brief))

    http = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    return LLMGateway.from_settings(Settings(_env_file=None), http)


async def scored(gateway: LLMGateway, max_steps: int = 4) -> ToolUseReport:
    return await evaluate_tool_use(
        DEFAULT_SCENARIOS, gateway, max_steps=max_steps, time_budget_seconds=30
    )


class TestToolUseEval:
    async def test_an_analyst_that_reads_the_right_source_meets_every_requirement(
        self,
    ) -> None:
        report = await scored(gateway_for(needed))

        assert report.signals_with_requirements == report.signals == 14
        assert report.required_tool_rate == 1.0
        assert report.decisions_without_required_tools == []
        assert report.invalid_tool_calls == 0
        assert (report.mean_steps, report.max_steps) == (2.0, 2)
        assert report.budget_exhaustion_rate == 0.0
        assert (report.provider, report.model) == ("lm_studio", "qwen-test")

    async def test_a_correct_decision_without_its_tools_is_reported_anyway(
        self,
    ) -> None:
        report = await scored(gateway_for(lambda _brief: None))

        assert report.required_tool_rate == 0.0
        assert report.tool_calls == 0
        assert (report.mean_steps, report.max_steps) == (1.0, 1)
        shortfalls = report.decisions_without_required_tools
        assert len(shortfalls) == report.signals
        # Confirming every signal matches the rules, so each one is also correct
        assert all(s.correct and s.decision == "confirm" for s in shortfalls)
        assert {s.hazard: s.missing for s in shortfalls}["poor_air_quality"] == [
            "get_air_quality"
        ]

    async def test_reading_the_wrong_source_does_not_meet_the_requirement(
        self,
    ) -> None:
        def wrong(brief: dict[str, Any]) -> str:
            air = brief["signal"]["hazard"] == "poor_air_quality"
            return "get_forecast" if air else "get_air_quality"

        report = await scored(gateway_for(wrong))

        assert report.required_tool_rate == 0.0
        assert report.invalid_tool_calls == 0
        assert report.tool_calls == report.signals

    async def test_an_unknown_tool_is_an_invalid_call(self) -> None:
        report = await scored(gateway_for(lambda _brief: "get_river_level"))

        assert report.invalid_tool_calls == report.tool_calls == report.signals
        assert report.required_tool_rate == 0.0

    async def test_running_out_of_steps_is_counted_and_is_not_a_decision(
        self,
    ) -> None:
        report = await scored(gateway_for(needed, then_submit=False), max_steps=2)

        assert report.budget_exhausted == report.signals
        assert report.budget_exhaustion_rate == 1.0
        assert report.decisions_without_required_tools == []
        assert report.max_steps == 2
