"""The calibration eval checks whether stated certainty predicts accuracy."""

import json
from collections.abc import Callable
from typing import Any

import httpx

from ews.core.settings import Settings
from ews.evals.calibration import CalibrationReport, evaluate_calibration
from ews.evals.runner import DEFAULT_SCENARIOS
from ews.llm.gateway import LLMGateway
from tests.conftest import model_turn, tool_call

Chooser = Callable[[dict[str, Any], int], tuple[str, bool]]


def gateway_for(choose: Chooser) -> LLMGateway:
    """A model whose certainty and confirmation ``choose`` sets per signal."""
    seen: dict[str, int] = {}

    def handle(request: httpx.Request) -> httpx.Response:
        messages = json.loads(request.content)["messages"]
        brief = json.loads(next(m for m in messages if m["role"] == "user")["content"])
        signal = brief["signal"]
        index = seen.setdefault(json.dumps(brief, sort_keys=True), len(seen))
        certainty, confirm = choose(signal, index)
        return httpx.Response(
            200,
            json=model_turn(
                tool_call(
                    "submit_assessment",
                    supported=confirm,
                    severity=signal["level"],
                    urgency="immediate",
                    certainty=certainty,
                    onset=signal["onset"],
                    expires=signal["expires"],
                    reasoning="The values are over the threshold.",
                    evidence=[f"{signal['metric']} {signal['peak_value']}"],
                )
            ),
        )

    http = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    return LLMGateway.from_settings(Settings(_env_file=None), http)


async def scored(choose: Chooser) -> CalibrationReport:
    return await evaluate_calibration(
        DEFAULT_SCENARIOS, gateway_for(choose), max_steps=3, time_budget_seconds=30
    )


class TestCalibrationEval:
    async def test_wrong_answers_marked_possible_make_certainty_track_accuracy(
        self,
    ) -> None:
        # The first six signals are dismissed (wrong) and say "possible";
        # the rest are confirmed (right) and say "likely"
        report = await scored(
            lambda _s, i: ("possible", False) if i < 6 else ("likely", True)
        )

        possible, likely = report.bands
        assert (possible.assessments, likely.assessments) == (6, 8)
        assert possible.decision_accuracy == 0.0
        assert likely.decision_accuracy == 1.0
        assert likely.severity_accuracy == 1.0
        assert report.verdict == "tracks"
        assert all(b.flagged is None for b in report.bands)

    async def test_certainty_that_ignores_accuracy_is_flagged_with_advice(
        self,
    ) -> None:
        # Always confirms, so everything is right whatever it claims
        report = await scored(lambda _s, i: ("likely" if i % 2 else "possible", True))

        assert report.verdict == "does_not_track"
        likely = report.bands[1]
        assert likely.flagged is not None
        assert "prompt" in report.finding
        assert "stop showing" in report.finding

    async def test_a_level_that_is_more_wrong_than_the_one_below_is_flagged(
        self,
    ) -> None:
        report = await scored(
            lambda _s, i: ("possible", True) if i < 6 else ("likely", False)
        )

        assert report.bands[1].decision_accuracy == 0.0
        assert report.bands[1].flagged is not None
        assert report.verdict == "does_not_track"

    async def test_one_certainty_level_alone_is_inconclusive(self) -> None:
        report = await scored(lambda _s, _i: ("likely", True))

        assert report.bands[0].assessments == 0
        assert report.bands[0].decision_accuracy is None
        assert report.verdict == "inconclusive"
        assert (report.signals, report.unassessed) == (14, 0)
        assert (report.provider, report.model) == ("lm_studio", "qwen-test")
