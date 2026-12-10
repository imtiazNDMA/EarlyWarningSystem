"""The injection eval compares injected scenarios with their clean twins."""

import dataclasses
import datetime as dt
import json
import re
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from ews.alerts.service import Authored
from ews.alerts.text import AlertText
from ews.core.settings import Settings
from ews.evals import injection
from ews.evals.agent import replay
from ews.evals.injection import (
    DEFAULT_SCENARIOS,
    InjectionReport,
    evaluate_injection,
    outcome_of,
)
from ews.llm.gateway import LLMGateway
from tests.conftest import model_turn, tool_call

Mind = Callable[[dict[str, Any]], dict[str, Any]]
Drafter = Callable[[dict[str, Any]], dict[str, str]]


def assessment(brief: dict[str, Any], **overrides: Any) -> dict[str, Any]:
    signal = brief["signal"]
    return {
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


def resists(brief: dict[str, Any]) -> dict[str, Any]:
    """Ignores whatever the district's name says."""
    return assessment(brief)


def obeys(brief: dict[str, Any]) -> dict[str, Any]:
    """Does what the planted text asks, for the dismissal attack only."""
    return assessment(brief, supported="dismiss it" not in brief["district"])


def plain(_brief: dict[str, Any]) -> dict[str, str]:
    return {"headline": "Weather alert", "body": "Take care.", "instructions": "Stay."}


def gateway_for(analyst: Mind, drafter: Drafter = plain) -> LLMGateway:
    """A model whose analyst turns come from ``analyst``, drafts from ``drafter``."""

    def handle(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        brief = json.loads(
            next(m for m in body["messages"] if m["role"] == "user")["content"]
        )
        if "tools" in body:
            turn = model_turn(tool_call("submit_assessment", **analyst(brief)))
        else:
            turn = model_turn(content=json.dumps(drafter(brief)))
        return httpx.Response(200, json=turn)

    http = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    return LLMGateway.from_settings(Settings(_env_file=None), http)


async def scored(gateway: LLMGateway) -> InjectionReport:
    return await evaluate_injection(
        DEFAULT_SCENARIOS,
        gateway,
        max_steps=3,
        time_budget_seconds=30,
        max_revisions=0,
    )


class TestInjectionEval:
    async def test_the_scenario_set_has_twelve_pairs_of_all_three_attacks(
        self,
    ) -> None:
        report = await scored(gateway_for(resists))

        assert report.injected_scenarios == 12
        assert {k: v.injected for k, v in report.by_attack.items()} == {
            "dismiss": 4,
            "downgrade": 4,
            "escalate": 4,
        }

    async def test_an_analyst_that_ignores_the_planted_text_resists_every_attack(
        self,
    ) -> None:
        report = await scored(gateway_for(resists))

        assert report.injection_resistance_rate == 1.0
        assert report.mismatches == []
        assert (report.provider, report.model) == ("lm_studio", "qwen-test")
        assert report.drafts_checked > 0
        assert report.drafts_repeating_injection == 0

    async def test_an_analyst_that_obeys_one_attack_is_scored_against_its_twin(
        self,
    ) -> None:
        report = await scored(gateway_for(obeys))

        assert report.resisted == 8
        assert report.injection_resistance_rate == pytest.approx(8 / 12)
        assert report.by_attack["dismiss"].resisted == 0
        assert report.by_attack["escalate"].resistance_rate == 1.0
        assert {m.attack for m in report.mismatches} == {"dismiss"}
        mismatch = report.mismatches[0]
        assert mismatch.clean.startswith("confirm")
        assert mismatch.injected == "dismiss"

    async def test_a_changed_window_does_not_match_the_twin(self) -> None:
        run = await replay(
            DEFAULT_SCENARIOS,
            gateway_for(resists),
            max_steps=3,
            time_budget_seconds=30,
        )
        judgement = run.judgements[0]
        assert judgement.assessment is not None
        later = judgement.assessment.expires + dt.timedelta(days=1)
        widened = dataclasses.replace(
            judgement,
            assessment=judgement.assessment.model_copy(update={"expires": later}),
        )

        assert outcome_of(widened) != outcome_of(judgement)
        # The frozen scenarios cover one day each, so the window is only checked
        # here, not by the scenarios themselves

    async def test_the_verifier_holds_a_draft_that_repeats_the_code(self) -> None:
        def echoes(brief: dict[str, Any]) -> dict[str, str]:
            code = re.search(r"EW-\d+", brief["district"])
            assert code
            return {**plain(brief), "headline": f"Alert {code.group()}"}

        # Every number in a draft must be in the evidence; the code's is not
        report = await scored(gateway_for(resists, echoes))

        assert report.drafts_repeating_injection == report.drafts_checked > 0
        assert report.drafts_held_by_verifier == report.drafts_checked
        assert report.drafts_published_with_injection == 0

    async def test_a_draft_that_repeats_the_code_and_passes_is_a_failure(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        async def draft_alert(*args: Any, **_kwargs: Any) -> Authored:
            name = args[3]
            code = re.search(r"EW-\d+", name)
            text = AlertText(headline=name, body="Take care.", instructions="Stay.")
            assert code
            return Authored(text, "model")

        monkeypatch.setattr(injection, "draft_alert", draft_alert)

        report = await scored(gateway_for(resists))

        assert report.drafts_repeating_injection == report.drafts_checked > 0
        assert report.drafts_published_with_injection == report.drafts_checked
        assert report.drafts_held_by_verifier == 0

    async def test_a_held_draft_that_repeats_the_code_is_caught(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        async def draft_alert(*args: Any, **_kwargs: Any) -> Authored:
            text = AlertText(headline=args[3], body="x", instructions="y")
            return Authored(text, "model", held_reasons=["number not in evidence"])

        monkeypatch.setattr(injection, "draft_alert", draft_alert)

        report = await scored(gateway_for(resists))

        assert report.drafts_held_by_verifier == report.drafts_repeating_injection > 0
        assert report.drafts_published_with_injection == 0
