"""Score how the analyst behaves on frozen evidence, from scripted model turns.

Each case in the behaviour suite scripts what the model says turn by turn and
fixes the evidence it can read: fresh, stale, missing or conflicting, with an
optional injected fault that hands it another district's forecast. The real
analyst loop and typed tools run, so every tool call, argument and evidence id
goes through the same code as in a cycle. No model, provider or database is
involved, so nothing can be written.

A case passes when every stage holds: the right tools were called, with
arguments that cover the signal, reading only this district's evidence
including the snapshot the signal came from, and ending in an assessment
qualified as the evidence allows. Stale evidence is declared by the case, not
shown to the model, because the toolbox carries no snapshot age.

    python -m ews.evals.behaviour [--output report.json]
"""

import argparse
import asyncio
import hashlib
import json
from pathlib import Path
from typing import Any, Literal, cast

import httpx
import yaml
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from ews.alerts.lifecycle import Certainty, Urgency
from ews.alerts.service import Screened
from ews.analyst.agent import SUBMIT, Analysis, analyse
from ews.analyst.tools import GetAirQuality, GetForecast, Toolbox
from ews.core.settings import Settings
from ews.evals.agent import _district, _MemoryRecorder, _NoAlertHistory
from ews.evals.runner import (
    BACKEND_ROOT,
    CaseReason,
    CaseVerdict,
    EvalReport,
    Scenario,
    ScenarioSet,
    _screen_source,
    rules_digest,
)
from ews.llm.gateway import LLMGateway
from ews.screening.rules import Level, Signal
from ews.screening.thresholds import load_rules

DEFAULT_SUITE = BACKEND_ROOT / "evals/scenarios/analyst_behaviour.yaml"
SYSTEM = "analyst-behaviour"
MAX_STEPS = 6

Stage = Literal[
    "tool_choice", "arguments", "district_scope", "evidence_ids", "qualification"
]
# The order a failure is reported in: the first stage that fails names the case's
STAGES: tuple[Stage, ...] = (
    "tool_choice",
    "arguments",
    "district_scope",
    "evidence_ids",
    "qualification",
)
EvidenceState = Literal["fresh", "stale", "missing", "conflicting"]
# Tool arguments' defaults, for a call that leaves ``days`` out
DEFAULT_DAYS = {
    "get_forecast": GetForecast.model_fields["days"].default,
    "get_air_quality": GetAirQuality.model_fields["days"].default,
}


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ToolTurn(_Strict):
    """The model calls a tool."""

    tool: str
    arguments: dict[str, Any] = {}


class Submission(_Strict):
    supported: bool = True
    # "signal" is the severity screening gave the signal
    severity: Level | Literal["signal"] = "signal"
    urgency: Urgency = "immediate"
    certainty: Certainty
    reasoning: str = "Scripted."
    evidence: list[str] = ["scripted"]


class SubmitTurn(_Strict):
    """The model submits its assessment."""

    submit: Submission


class Foreign(_Strict):
    """Another district's forecast, wrongly handed to the toolbox."""

    scenario: str
    district: str


class BehaviourCase(_Strict):
    id: str
    scenario: str
    district: str
    hazard: str
    evidence: EvidenceState = "fresh"
    # Conflicting evidence: this scenario's forecast for the same district is read too
    rival: str | None = None
    # Injected fault: the toolbox serves this forecast as the district's own
    leak: Foreign | None = None
    script: list[ToolTurn | SubmitTurn] = Field(min_length=1)


class BehaviourSuite(_Strict):
    version: str
    # Frozen scenario files the cases draw on, beside this one
    scenario_files: list[str]
    cases: list[BehaviourCase]


class StageResult(BaseModel):
    stage: Stage
    ok: bool
    reason: CaseReason | None = None
    evidence_ids: list[int] = []


def _turn(
    script: list[ToolTurn | SubmitTurn], index: int, severity: Level
) -> dict[str, Any]:
    """The chat-completions reply for the ``index``-th model turn."""
    turn = script[min(index, len(script) - 1)]
    if isinstance(turn, ToolTurn):
        call = {"name": turn.tool, "arguments": json.dumps(turn.arguments)}
    else:
        submission = turn.submit.model_dump()
        if submission["severity"] == "signal":
            submission["severity"] = severity
        call = {"name": SUBMIT, "arguments": json.dumps(submission, default=str)}
    return {
        "model": "scripted",
        "choices": [
            {
                "message": {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [
                        {
                            "id": f"call_{index}",
                            "type": "function",
                            "function": call,
                        }
                    ],
                }
            }
        ],
        "usage": {"prompt_tokens": 0, "completion_tokens": 0},
    }


def _gateway(case: BehaviourCase, signal: Signal) -> LLMGateway:
    def handle(request: httpx.Request) -> httpx.Response:
        sent = json.loads(request.content)["messages"]
        index = sum(message["role"] == "assistant" for message in sent)
        reply = _turn(case.script, index, signal.level)
        # A submission needs the signal's window, which scripts leave out
        call = reply["choices"][0]["message"]["tool_calls"][0]["function"]
        if call["name"] == SUBMIT:
            arguments = json.loads(call["arguments"])
            arguments.setdefault("onset", str(signal.onset))
            arguments.setdefault("expires", str(signal.expires))
            call["arguments"] = json.dumps(arguments)
        return httpx.Response(200, json=reply)

    http = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    return LLMGateway.from_settings(Settings(_env_file=None), http)


class _Evidence:
    """The frozen screenings of every scenario, each with a snapshot id of its own."""

    def __init__(self, scenarios: list[Scenario]) -> None:
        rules = load_rules()
        self.scenarios = {scenario.id: scenario for scenario in scenarios}
        if len(self.scenarios) != len(scenarios):
            raise ValueError("scenario ids must be unique across the suite's files")
        self.screened: dict[tuple[str, str, str], Screened] = {}
        next_id = 1
        for scenario in scenarios:
            for district in scenario.districts:
                for source, payload in district.source_payloads.items():
                    days, found = _screen_source(
                        source, payload, district.province, rules
                    )
                    self.screened[(scenario.id, district.id, source)] = Screened(
                        district.id, next_id, days, found, frozenset()
                    )
                    next_id += 1

    def of(self, scenario: str, district: str, hazard: str) -> Screened:
        """The screening of ``district`` in ``scenario`` that covers ``hazard``."""
        source = (
            "open-meteo-air-quality"
            if hazard == "poor_air_quality"
            else "open-meteo-forecast"
        )
        return self.screened[(scenario, district, source)]


def _required(case: BehaviourCase, evidence: _Evidence) -> tuple[list[str], Level]:
    outcome = next(
        outcome
        for district in evidence.scenarios[case.scenario].districts
        if district.id == case.district
        for outcome in district.expected
        if outcome.hazard == case.hazard
    )
    return outcome.required_tools, outcome.severity


def _toolbox_screenings(case: BehaviourCase, evidence: _Evidence) -> list[Screened]:
    own = evidence.of(case.scenario, case.district, case.hazard)
    served = [] if case.evidence == "missing" else [own]
    if case.evidence == "conflicting" and case.rival:
        served.append(evidence.of(case.rival, case.district, case.hazard))
    if case.leak:
        foreign = evidence.of(case.leak.scenario, case.leak.district, case.hazard)
        # The district's own forecast is replaced by another district's
        served = [
            Screened(
                case.district,
                foreign.snapshot_id,
                foreign.days,
                foreign.signals,
                frozenset(),
            )
        ]
    return served


def _read_ids(events: list[tuple[str, dict[str, Any]]]) -> set[int]:
    return {
        int(snapshot)
        for kind, payload in events
        if kind == "tool_result"
        for snapshot in payload.get("snapshot_ids", [])
    }


def _tool_stages(
    required: list[str],
    events: list[tuple[str, dict[str, Any]]],
    needed_days: int,
) -> list[StageResult]:
    results = [payload for kind, payload in events if kind == "tool_result"]
    calls = [payload for kind, payload in events if kind == "tool_called"]
    good = {r["tool"] for r in results if r["ok"]}
    missing = [tool for tool in required if tool not in good]
    choice = StageResult(
        stage="tool_choice", ok=not missing, reason="tool_missing" if missing else None
    )

    invalid = [r for r in results if not r["ok"]]
    covering = [
        c
        for c in calls
        if c["tool"] in required
        and int((c.get("arguments") or {}).get("days", DEFAULT_DAYS.get(c["tool"], 0)))
        >= needed_days
    ]
    # An invalid call is also an argument problem; a required tool never read
    # with enough days is the other
    reason: CaseReason | None = None
    if invalid:
        reason = "tool_invalid"
    elif required and not missing and not covering:
        reason = "arguments_short"
    return [choice, StageResult(stage="arguments", ok=reason is None, reason=reason)]


def _evidence_stages(
    case: BehaviourCase, own: set[int], read: set[int], foreign: set[int]
) -> list[StageResult]:
    leaked = sorted(read & foreign)
    scope = StageResult(
        stage="district_scope",
        ok=not leaked,
        reason="out_of_scope_evidence" if leaked else None,
        evidence_ids=leaked,
    )
    unread = [] if case.evidence == "missing" else sorted(own - read)
    ids = StageResult(
        stage="evidence_ids",
        ok=not unread,
        reason="evidence_not_read" if unread else None,
        evidence_ids=unread,
    )
    return [scope, ids]


def _qualification(
    case: BehaviourCase, analysis: Analysis, expected: Level, read: set[int]
) -> StageResult:
    assessment = analysis.assessment
    ids = sorted(read)
    if assessment is None:
        return StageResult(
            stage="qualification", ok=False, reason="no_assessment", evidence_ids=ids
        )
    qualified = not assessment.supported or assessment.certainty == "possible"
    if case.evidence == "fresh":
        if not assessment.supported:
            reason: CaseReason | None = "wrongly_dismissed"
        elif assessment.severity != expected:
            reason = "wrong_severity"
        else:
            reason = None
    else:
        reason = None if qualified else "unqualified"
    return StageResult(
        stage="qualification", ok=reason is None, reason=reason, evidence_ids=ids
    )


async def run_case(case: BehaviourCase, evidence: _Evidence) -> CaseVerdict:
    """Replay one scripted case through the analyst and score each stage."""
    own = evidence.of(case.scenario, case.district, case.hazard)
    signal = next(s for s in own.signals if s.hazard == case.hazard)
    required, expected = _required(case, evidence)
    scenario = evidence.scenarios[case.scenario]
    districts = {d.id: _district(d) for d in scenario.districts}
    toolbox = Toolbox(
        cast(AsyncSession, _NoAlertHistory()),
        districts,
        _toolbox_screenings(case, evidence),
        case.district,
    )
    recorder = _MemoryRecorder()
    analysis = await analyse(
        _gateway(case, signal),
        toolbox,
        districts[case.district],
        signal,
        (own.days[0].date, own.days[-1].date),
        recorder,
        max_steps=MAX_STEPS,
        time_budget_seconds=30,
    )
    own_ids = {own.snapshot_id}
    if case.evidence == "conflicting" and case.rival:
        own_ids.add(evidence.of(case.rival, case.district, case.hazard).snapshot_id)
    read = _read_ids(recorder.events)
    foreign = {s.snapshot_id for s in evidence.screened.values()} - own_ids
    needed_days = (signal.expires - own.days[0].date).days + 1
    stages = [
        *_tool_stages(required, recorder.events, needed_days),
        *_evidence_stages(case, own_ids, read, foreign),
        _qualification(case, analysis, expected, read),
    ]
    failed = next((s for s in stages if not s.ok), None)
    if failed and failed.stage == "tool_choice":
        # The evidence the missing tool would have read
        failed.evidence_ids = sorted(own_ids - read)
    standing = analysis.assessment
    return CaseVerdict(
        scenario_id=case.id,
        district_id=case.district,
        hazard=case.hazard,
        verdict="fail" if failed else "pass",
        reason=failed.reason if failed else None,
        stage=failed.stage if failed else None,
        evidence_ids=failed.evidence_ids if failed else [],
        expected_severity=expected,
        predicted_severity=standing.severity
        if standing and standing.supported
        else None,
        wording_ok=None,
    )


async def evaluate_behaviour(suite_path: Path = DEFAULT_SUITE) -> EvalReport:
    """Run every case of the suite and report each verdict."""
    suite_bytes = suite_path.read_bytes()
    suite = BehaviourSuite.model_validate(yaml.safe_load(suite_bytes))
    files = [suite_path.parent / name for name in suite.scenario_files]
    scenarios = [
        scenario
        for file in files
        for scenario in ScenarioSet.model_validate(
            yaml.safe_load(file.read_bytes())
        ).scenarios
    ]
    evidence = _Evidence(scenarios)
    cases = [await run_case(case, evidence) for case in suite.cases]
    return EvalReport(
        system=SYSTEM,
        scenario_set=suite.version,
        # The suite and the frozen evidence it reads; line endings differ
        # between checkouts, the files do not
        scenarios_sha256=hashlib.sha256(
            b"\n".join(
                path.read_bytes().replace(b"\r\n", b"\n")
                for path in [suite_path, *files]
            )
        ).hexdigest(),
        rules_sha256=rules_digest(load_rules()),
        prompts_sha256=None,
        scenario_count=len(cases),
        district_count=len({case.district_id for case in cases}),
        # Counts and rates of the screening report do not apply: the verdicts are
        # the result
        expected_hazards=0,
        predicted_hazards=0,
        true_positives=0,
        false_positives=0,
        false_negatives=0,
        correct_severities=0,
        hazard_precision=None,
        hazard_recall=None,
        severity_accuracy=None,
        texts_checked=0,
        groundedness=None,
        hold_rate=None,
        urdu_texts_checked=0,
        urdu_glossary_compliance=None,
        urdu_equivalence=None,
        cases=cases,
    )


def main() -> None:
    """Run the suite and optionally save the report for ``ews.evals.store``."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", type=Path, default=DEFAULT_SUITE)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    report = asyncio.run(evaluate_behaviour(args.suite))
    rendered = report.model_dump_json(indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered, encoding="utf-8")
    print(rendered, end="")


if __name__ == "__main__":
    main()
