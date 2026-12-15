"""Importing evaluation reports and reading them back as staff."""

import json

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ews.auth.service import Role
from ews.evals.models import EvalCaseRecord
from ews.evals.runner import DEFAULT_SCENARIOS, evaluate
from ews.evals.store import IncompatibleReportError, import_report
from tests.test_auth import signed_in

URL = "/api/monitoring/evals"


def report_bytes(*, fail_first: bool = False, **changes: object) -> bytes:
    data = evaluate(DEFAULT_SCENARIOS).model_dump(mode="json")
    if fail_first:
        data["cases"][0].update(
            verdict="fail", reason="missed", predicted_severity=None
        )
    data.update(changes)
    return json.dumps(data).encode()


class TestImport:
    async def test_importing_twice_stores_one_report(
        self, db_session: AsyncSession
    ) -> None:
        first = await import_report(db_session, report_bytes())
        second = await import_report(db_session, report_bytes())

        assert first[1] is True
        assert second == (first[0], False)
        assert await db_session.scalar(select(func.count(EvalCaseRecord.id))) == 14

    @pytest.mark.parametrize("version", [1, 3, None])
    async def test_rejects_another_report_version(
        self, db_session: AsyncSession, version: int | None
    ) -> None:
        with pytest.raises(IncompatibleReportError):
            await import_report(db_session, report_bytes(report_version=version))

    async def test_rejects_a_report_missing_fields(
        self, db_session: AsyncSession
    ) -> None:
        raw = json.dumps({"report_version": 2, "system": "rules-only"}).encode()

        with pytest.raises(IncompatibleReportError):
            await import_report(db_session, raw)

    async def test_rejects_something_that_is_not_json(
        self, db_session: AsyncSession
    ) -> None:
        with pytest.raises(IncompatibleReportError):
            await import_report(db_session, b"not json")


class TestAccess:
    async def test_refuses_anyone_signed_out(self, client: AsyncClient) -> None:
        assert (await client.get(URL)).status_code == 401

    @pytest.mark.parametrize("role", ["viewer", "reviewer"])
    async def test_refuses_anyone_below_admin(
        self, client: AsyncClient, db_session: AsyncSession, role: Role
    ) -> None:
        await signed_in(client, db_session, f"as-{role}", role)
        report_id, _ = await import_report(db_session, report_bytes())

        assert (await client.get(URL)).status_code == 403
        assert (await client.get(f"{URL}/{report_id}")).status_code == 403


class TestReading:
    async def test_lists_reports_with_scope_and_denominators(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        await signed_in(client, db_session, "ops", "admin")
        await import_report(db_session, report_bytes(fail_first=True))

        [report] = (await client.get(URL)).json()

        assert report["system"] == "rules-only"
        assert "nothing about a language model" in report["scope"]
        assert report["expected_hazards"] == 14
        assert report["cases_total"] == 14
        assert report["cases_failed"] == 1
        # Nothing was checked, so the rate is missing rather than zero
        assert report["texts_checked"] > 0
        assert report["urdu_texts_checked"] == 0
        assert report["urdu_equivalence"] is None

    async def test_detail_lists_failed_cases_first(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        await signed_in(client, db_session, "ops", "admin")
        report_id, _ = await import_report(db_session, report_bytes(fail_first=True))

        body = (await client.get(f"{URL}/{report_id}")).json()
        failed_only = (await client.get(f"{URL}/{report_id}?verdict=fail")).json()

        assert [case["verdict"] for case in body["cases"]][:2] == ["fail", "pass"]
        assert body["cases"][0]["reason"] == "missed"
        assert len(failed_only["cases"]) == 1

    async def test_cases_carry_identifiers_and_levels_only(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        await signed_in(client, db_session, "ops", "admin")
        report_id, _ = await import_report(db_session, report_bytes(fail_first=True))

        case = (await client.get(f"{URL}/{report_id}")).json()["cases"][0]

        assert set(case) == {
            "id", "scenario_id", "district_id", "hazard", "verdict", "reason",
            "expected_severity", "predicted_severity", "wording_ok",
            "stage", "evidence_ids",
        }  # fmt: skip

    async def test_unknown_report_is_not_found(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        await signed_in(client, db_session, "ops", "admin")

        assert (await client.get(f"{URL}/999999")).status_code == 404
