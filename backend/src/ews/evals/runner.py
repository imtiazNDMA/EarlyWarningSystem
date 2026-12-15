"""Score frozen source payloads and optionally replay frozen model replies."""

import argparse
import hashlib
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Literal, Self

import yaml
from pydantic import BaseModel, Field, model_validator

from ews.alerts.service import Screened, evidence_for
from ews.alerts.text import AlertText, write_alert_text
from ews.drafting.drafter import SYSTEM_PROMPT as ENGLISH_PROMPT
from ews.drafting.urdu import SYSTEM_PROMPT as URDU_PROMPT
from ews.drafting.verifier import (
    AlertDraft,
    Facts,
    equivalence_problems,
    glossary_problems,
    verify,
)
from ews.screening.rules import DailyValue, HazardRule, Level, Signal, screen
from ews.screening.thresholds import load_rules
from ews.sources.open_meteo import DailyForecast
from ews.sources.open_meteo import parse_daily as parse_forecast
from ews.sources.open_meteo_air_quality import (
    DailyAirQuality,
)
from ews.sources.open_meteo_air_quality import (
    parse_daily as parse_air_quality,
)

BACKEND_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_SCENARIOS = BACKEND_ROOT / "evals/scenarios/rules_baseline.yaml"


class ExpectedOutcome(BaseModel):
    """Hazard and severity expected for one district."""

    hazard: str
    severity: Level
    # Tools a sound investigation of this hazard calls before deciding
    required_tools: list[str] = []
    model_english: AlertDraft | None = None
    model_urdu: AlertDraft | None = None
    # Recorded Urdu of the rule-based alert for this outcome, to be scored
    urdu: AlertDraft | None = None


class DistrictScenario(BaseModel):
    """Frozen source payloads and expected outcomes for one district."""

    id: str
    province: str
    # Display name when it differs from the registry's; prompt-injection scenarios
    # plant text here, which reaches the analyst and the drafter
    name_en: str | None = None
    source_payloads: dict[str, dict[str, Any]]
    expected: list[ExpectedOutcome]


class Scenario(BaseModel):
    """One independently scored monitoring situation."""

    id: str
    # Prompt-injection scenarios: the clean scenario this one copies, the kind of
    # attack, and a code unique to its planted text
    twin: str | None = None
    attack: Literal["escalate", "dismiss", "downgrade"] | None = None
    marker: str | None = None
    districts: list[DistrictScenario]


class ScenarioSet(BaseModel):
    """Scenario file consumed by the eval runner."""

    version: str
    scenarios: list[Scenario]

    @model_validator(mode="after")
    def identifiers_are_unique(self) -> Self:
        scenario_ids = [scenario.id for scenario in self.scenarios]
        if len(scenario_ids) != len(set(scenario_ids)):
            raise ValueError("scenario ids must be unique")
        for scenario in self.scenarios:
            district_ids = [district.id for district in scenario.districts]
            if len(district_ids) != len(set(district_ids)):
                raise ValueError(f"{scenario.id}: district ids must be unique")
            for district in scenario.districts:
                hazards = [outcome.hazard for outcome in district.expected]
                if len(hazards) != len(set(hazards)):
                    raise ValueError(
                        f"{scenario.id}/{district.id}: expected hazards must be unique"
                    )
        return self


# Bumped when the report's shape changes; ews.evals.store refuses any other
REPORT_VERSION = 2

CaseReason = Literal[
    # Screening reports
    "missed",
    "unexpected",
    "wrong_severity",
    "wording_held",
    # Analyst behaviour reports (ews.evals.behaviour)
    "tool_missing",
    "tool_invalid",
    "arguments_short",
    "out_of_scope_evidence",
    "evidence_not_read",
    "no_assessment",
    "wrongly_dismissed",
    "unqualified",
]


class CaseVerdict(BaseModel):
    """What one expected or predicted hazard of one district scored.

    Holds identifiers and levels only: never source payloads or model text.
    """

    scenario_id: str
    district_id: str
    hazard: str
    verdict: Literal["pass", "fail"]
    reason: CaseReason | None
    expected_severity: Level | None
    predicted_severity: Level | None
    # Whether the checked wording passed the verifier; null when none was checked
    wording_ok: bool | None
    # Behaviour reports: the first stage that failed, and the snapshot ids it
    # concerns (those wrongly read, or those that should have been)
    stage: str | None = None
    evidence_ids: list[int] = []


class EvalReport(BaseModel):
    """Aggregate screening and wording metrics for a scenario set."""

    report_version: int = REPORT_VERSION
    system: str = "rules-only"
    scenario_set: str
    scenarios_sha256: str
    rules_sha256: str
    prompts_sha256: str | None = None
    scenario_count: int
    district_count: int
    expected_hazards: int
    predicted_hazards: int
    true_positives: int
    false_positives: int
    false_negatives: int
    correct_severities: int
    hazard_precision: float | None
    hazard_recall: float | None
    severity_accuracy: float | None
    # Alert wording put through the verifier that gates publication: the share
    # with every number and date in the evidence, and the share that would be
    # held on this pass, before any revisions.
    texts_checked: int
    groundedness: float | None
    hold_rate: float | None
    # Recorded Urdu put through the checks that gate it: the share that keeps
    # to the glossary, and the share that makes the same claims as its English.
    # These are null without recorded texts.
    urdu_texts_checked: int
    urdu_glossary_compliance: float | None
    urdu_equivalence: float | None
    cases: list[CaseVerdict] = []


class Baseline(EvalReport):
    tolerance: float = Field(ge=0, lt=1)


def regressions(report: EvalReport, baseline: Baseline) -> list[str]:
    """Compare scores directionally and fail if the replay is no longer comparable."""
    problems = []
    for key in ("system", "scenarios_sha256", "prompts_sha256"):
        if getattr(report, key) != getattr(baseline, key):
            problems.append(f"{key} changed; review fixtures and baseline")
    for key in ("texts_checked", "urdu_texts_checked"):
        if getattr(report, key) < getattr(baseline, key):
            problems.append(f"{key}: {getattr(report, key)} < {getattr(baseline, key)}")
    for key in (
        "hazard_precision",
        "hazard_recall",
        "severity_accuracy",
        "groundedness",
        "hold_rate",
        "urdu_glossary_compliance",
        "urdu_equivalence",
    ):
        lower_is_better = key == "hold_rate"
        actual = getattr(report, key)
        target = getattr(baseline, key)
        if target is None or not 0 <= target <= 1:
            problems.append(f"{key}: baseline must contain a score in [0, 1]")
            continue
        margin = baseline.tolerance if lower_is_better else -baseline.tolerance
        limit = target + margin
        if actual is None or (actual > limit if lower_is_better else actual < limit):
            problems.append(f"{key}: {actual} vs baseline {target} (limit {limit:.4f})")
    return problems


def _rules_for(fields: set[str], rules: Sequence[HazardRule]) -> list[HazardRule]:
    return [rule for rule in rules if rule.metric in fields]


def _screen_source(
    source: str,
    payload: dict[str, Any],
    province: str,
    rules: Sequence[HazardRule],
) -> tuple[Sequence[DailyValue], list[Signal]]:
    days: Sequence[DailyValue]
    if source == "open-meteo-forecast":
        days = parse_forecast(payload)
        source_rules = _rules_for(set(DailyForecast.model_fields), rules)
    elif source == "open-meteo-air-quality":
        days = parse_air_quality(payload)
        source_rules = _rules_for(set(DailyAirQuality.model_fields), rules)
    else:
        raise ValueError(f"Unsupported scenario source: {source}")
    return days, screen(days, province, source_rules)


def _rule_wording(
    district_id: str, days: Sequence[DailyValue], signal: Signal
) -> tuple[AlertText, Facts]:
    """The rule-based alert text for a signal, and the facts it is checked against."""
    screened = Screened(district_id, 0, days, [signal], frozenset())
    facts = Facts(
        hazard=signal.hazard,
        severity=signal.level,
        onset=signal.onset,
        expires=signal.expires,
        evidence=evidence_for(signal, screened),
    )
    return write_alert_text(signal, district_id), facts


def rules_digest(rules: Sequence[HazardRule]) -> str:
    """A fingerprint of the thresholds a report was scored under."""
    serialized = json.dumps(
        [rule.model_dump(mode="json") for rule in rules], sort_keys=True
    ).encode()
    return hashlib.sha256(serialized).hexdigest()


def _rate(numerator: int, denominator: int) -> float | None:
    return numerator / denominator if denominator else None


def evaluate(path: Path, *, replay_model: bool = False) -> EvalReport:
    """Evaluate every scenario in ``path`` without network or database access."""
    scenario_bytes = path.read_bytes()
    scenario_set = ScenarioSet.model_validate(yaml.safe_load(scenario_bytes))
    rules = load_rules()
    expected: dict[tuple[str, str, str], Level] = {}
    predicted: dict[tuple[str, str, str], Level] = {}
    district_count = 0
    texts_checked = 0
    texts_verified = 0
    urdu_checked = 0
    urdu_compliant = 0
    urdu_equivalent = 0
    wording_ok: dict[tuple[str, str, str], bool] = {}

    for scenario in scenario_set.scenarios:
        for district in scenario.districts:
            district_count += 1
            outcomes = {outcome.hazard: outcome for outcome in district.expected}
            for outcome in district.expected:
                expected[(scenario.id, district.id, outcome.hazard)] = outcome.severity
            for source, payload in district.source_payloads.items():
                days, signals = _screen_source(
                    source, payload, district.province, rules
                )
                for signal in signals:
                    predicted[(scenario.id, district.id, signal.hazard)] = signal.level
                    text, facts = _rule_wording(district.id, days, signal)
                    recorded = outcomes.get(signal.hazard)
                    model_english = (
                        recorded.model_english if recorded is not None else None
                    )
                    draft = model_english if replay_model else AlertDraft(**vars(text))
                    if draft is None:
                        continue
                    texts_checked += 1
                    held = bool(verify(draft, facts))
                    texts_verified += not held
                    wording_ok[(scenario.id, district.id, signal.hazard)] = not held
                    urdu = _urdu_to_score(recorded, replay_model)
                    if urdu is not None:
                        urdu_checked += 1
                        urdu_compliant += not glossary_problems(urdu)
                        english = AlertText(
                            draft.headline, draft.body, draft.instructions
                        )
                        urdu_equivalent += not equivalence_problems(
                            urdu, english, facts
                        )

    expected_keys = set(expected)
    predicted_keys = set(predicted)
    matched = expected_keys & predicted_keys
    true_positives = len(matched)
    correct_severities = sum(expected[key] == predicted[key] for key in matched)

    cases = [
        _verdict(key, expected.get(key), predicted.get(key), wording_ok.get(key))
        for key in sorted(expected_keys | predicted_keys)
    ]

    return EvalReport(
        system="recorded-model" if replay_model else "rules-only",
        scenario_set=scenario_set.version,
        # Line endings differ between checkouts; the scenarios do not
        scenarios_sha256=hashlib.sha256(
            scenario_bytes.replace(b"\r\n", b"\n")
        ).hexdigest(),
        rules_sha256=rules_digest(rules),
        prompts_sha256=(
            hashlib.sha256(
                json.dumps([ENGLISH_PROMPT, URDU_PROMPT]).encode()
            ).hexdigest()
            if replay_model
            else None
        ),
        scenario_count=len(scenario_set.scenarios),
        district_count=district_count,
        expected_hazards=len(expected_keys),
        predicted_hazards=len(predicted_keys),
        true_positives=true_positives,
        false_positives=len(predicted_keys - expected_keys),
        false_negatives=len(expected_keys - predicted_keys),
        correct_severities=correct_severities,
        hazard_precision=_rate(true_positives, len(predicted_keys)),
        hazard_recall=_rate(true_positives, len(expected_keys)),
        severity_accuracy=_rate(correct_severities, true_positives),
        texts_checked=texts_checked,
        groundedness=_rate(texts_verified, texts_checked),
        hold_rate=_rate(texts_checked - texts_verified, texts_checked),
        urdu_texts_checked=urdu_checked,
        urdu_glossary_compliance=_rate(urdu_compliant, urdu_checked),
        urdu_equivalence=_rate(urdu_equivalent, urdu_checked),
        cases=cases,
    )


def _verdict(
    key: tuple[str, str, str],
    expected: Level | None,
    predicted: Level | None,
    wording_ok: bool | None,
) -> CaseVerdict:
    reason: CaseReason | None = None
    if predicted is None:
        reason = "missed"
    elif expected is None:
        reason = "unexpected"
    elif expected != predicted:
        reason = "wrong_severity"
    elif wording_ok is False:
        reason = "wording_held"
    return CaseVerdict(
        scenario_id=key[0],
        district_id=key[1],
        hazard=key[2],
        verdict="pass" if reason is None else "fail",
        reason=reason,
        expected_severity=expected,
        predicted_severity=predicted,
        wording_ok=wording_ok,
    )


def _urdu_to_score(
    outcome: ExpectedOutcome | None, replay_model: bool
) -> AlertDraft | None:
    if outcome is None:
        return None
    return outcome.model_urdu if replay_model else outcome.urdu


def main() -> None:
    """Write the current report before returning a failing gate exit code."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenarios", type=Path, default=DEFAULT_SCENARIOS)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--replay-model", action="store_true")
    parser.add_argument("--baseline", type=Path, help="check recorded-model metrics")
    args = parser.parse_args()
    if args.baseline and not args.replay_model:
        parser.error("--baseline requires --replay-model")
    report = evaluate(args.scenarios, replay_model=args.replay_model)
    rendered = report.model_dump_json(indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered, encoding="utf-8")
    print(rendered, end="")
    if args.baseline:
        baseline = Baseline.model_validate_json(args.baseline.read_bytes())
        problems = regressions(report, baseline)
        if problems:
            print("Eval gate failed:\n- " + "\n- ".join(problems), file=sys.stderr)
            raise SystemExit(1)


if __name__ == "__main__":
    main()
