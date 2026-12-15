"""The analyst behaviour suite: scripted turns scored on frozen evidence."""

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from ews.evals.behaviour import STAGES, evaluate_behaviour
from ews.evals.runner import CaseVerdict, EvalReport
from ews.evals.store import import_report
from tests.test_auth import signed_in

# Each injected regression, and where the suite must say it failed
REGRESSIONS = {
    "regress-reads-no-evidence": ("tool_choice", "tool_missing", [4]),
    "regress-reads-the-wrong-source": ("tool_choice", "tool_missing", [4]),
    "regress-reads-too-few-days": ("arguments", "arguments_short", []),
    "regress-invalid-argument": ("arguments", "tool_invalid", []),
    "regress-reads-another-districts-forecast": (
        "district_scope",
        "out_of_scope_evidence",
        [6],
    ),
    "regress-dismisses-fresh-evidence": ("qualification", "wrongly_dismissed", [4]),
    "regress-confirms-conflicting-forecast": ("qualification", "unqualified", [1, 4]),
    "regress-confirms-without-air-quality-data": ("qualification", "unqualified", []),
    "regress-confirms-stale-forecast": ("qualification", "unqualified", [4]),
}


@pytest.fixture(scope="module")
async def report() -> EvalReport:
    return await evaluate_behaviour()


def case(report: EvalReport, case_id: str) -> CaseVerdict:
    return next(c for c in report.cases if c.scenario_id == case_id)


class TestBehaviourSuite:
    async def test_clean_cases_pass_every_stage(self, report: EvalReport) -> None:
        clean = [c for c in report.cases if c.scenario_id.startswith("clean-")]

        assert len(clean) == 6
        assert all(c.verdict == "pass" and c.stage is None for c in clean)
        assert all(c.reason is None and c.evidence_ids == [] for c in clean)

    @pytest.mark.parametrize("case_id", REGRESSIONS)
    async def test_each_injected_regression_fails_at_its_stage(
        self, report: EvalReport, case_id: str
    ) -> None:
        stage, reason, evidence_ids = REGRESSIONS[case_id]

        result = case(report, case_id)

        assert (result.verdict, result.stage, result.reason) == ("fail", stage, reason)
        assert result.evidence_ids == evidence_ids

    async def test_every_case_is_a_clean_one_or_a_listed_regression(
        self, report: EvalReport
    ) -> None:
        ids = {c.scenario_id for c in report.cases}

        assert ids == {i for i in ids if i.startswith("clean-")} | set(REGRESSIONS)

    async def test_another_districts_snapshot_is_named_as_out_of_scope(
        self, report: EvalReport
    ) -> None:
        result = case(report, "regress-reads-another-districts-forecast")

        # Snapshot 6 is Jacobabad's forecast; Lahore's own is not among those read
        assert result.district_id == "lahore"
        assert result.evidence_ids == [6]

    async def test_stages_are_reported_in_a_fixed_order(self) -> None:
        assert STAGES == (
            "tool_choice",
            "arguments",
            "district_scope",
            "evidence_ids",
            "qualification",
        )

    async def test_the_report_is_for_the_behaviour_suite_and_scores_no_screening(
        self, report: EvalReport
    ) -> None:
        assert report.system == "analyst-behaviour"
        assert report.scenario_set == "analyst-behaviour-v1"
        assert report.scenario_count == len(report.cases) == 15
        assert report.hazard_recall is None
        assert report.hazard_precision is None

    async def test_running_it_twice_gives_the_same_report(
        self, report: EvalReport
    ) -> None:
        assert (await evaluate_behaviour()).model_dump() == report.model_dump()


class TestInEvaluationCenter:
    async def test_failing_stage_reason_and_evidence_ids_reach_the_staff_view(
        self, client: AsyncClient, db_session: AsyncSession, report: EvalReport
    ) -> None:
        await signed_in(client, db_session, "ops", "admin")
        report_id, _ = await import_report(
            db_session, report.model_dump_json().encode()
        )

        body = (
            await client.get(f"/api/monitoring/evals/{report_id}?verdict=fail")
        ).json()

        leak = next(
            c
            for c in body["cases"]
            if c["scenario_id"] == "regress-reads-another-districts-forecast"
        )
        assert (leak["stage"], leak["reason"], leak["evidence_ids"]) == (
            "district_scope",
            "out_of_scope_evidence",
            [6],
        )
        assert "not a live model" in body["report"]["scope"]
        assert body["report"]["cases_failed"] == 9
