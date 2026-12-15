"""Staff view of imported evaluation reports and their failed cases.

Admin only. Reads stored identifiers, levels and aggregate scores: no source
payloads and no model text are kept, so none can be shown.
"""

import datetime as dt
from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import func, select

from ews.api.dependencies import SessionDep
from ews.api.routers.monitoring import AdminDep
from ews.evals.models import EvalCaseRecord, EvalReportRecord
from ews.evals.runner import CaseReason

router = APIRouter(prefix="/monitoring/evals", tags=["monitoring"])

# A report lists at most this many cases
MAX_CASES = 500
RECENT_REPORTS = 20

SCOPES = {
    "rules-only": (
        "Scores the screening rules and the rule-written alert text on frozen "
        "scenarios. It says nothing about a language model."
    ),
    "analyst-behaviour": (
        "Replays scripted analyst turns against frozen forecast evidence, through "
        "the real analyst loop and tools. It checks tool use, evidence and "
        "qualification, not a live model."
    ),
    "recorded-model": (
        "Replays recorded model replies against frozen scenarios. It is not a "
        "measurement of the live model."
    ),
}


class EvalReportSummary(BaseModel):
    id: int
    system: str
    # What the scores do and do not show
    scope: str
    scenario_set: str
    scenarios_sha256: str
    rules_sha256: str
    prompts_sha256: str | None
    imported_at: dt.datetime
    scenario_count: int
    district_count: int
    # The denominators of the rates below
    expected_hazards: int
    predicted_hazards: int
    true_positives: int
    texts_checked: int
    urdu_texts_checked: int
    # Null when nothing was there to score: shown as "not scored", never as 0
    hazard_precision: float | None
    hazard_recall: float | None
    severity_accuracy: float | None
    groundedness: float | None
    hold_rate: float | None
    urdu_glossary_compliance: float | None
    urdu_equivalence: float | None
    cases_total: int
    cases_failed: int


class EvalCase(BaseModel):
    id: int
    scenario_id: str
    district_id: str
    hazard: str
    verdict: Literal["pass", "fail"]
    reason: CaseReason | None
    expected_severity: str | None
    predicted_severity: str | None
    wording_ok: bool | None
    # Behaviour reports: the first stage that failed and the snapshot ids it concerns
    stage: str | None
    evidence_ids: list[int]


class EvalReportDetail(BaseModel):
    report: EvalReportSummary
    # Failed cases first; at most MAX_CASES
    cases: list[EvalCase]


def _summary(record: EvalReportRecord, total: int, failed: int) -> EvalReportSummary:
    metrics: dict[str, Any] = record.metrics
    return EvalReportSummary(
        id=record.id,
        scope=SCOPES.get(
            record.system, "Unrecognised system: read the scores with care."
        ),
        imported_at=record.imported_at,
        cases_total=total,
        cases_failed=failed,
        **{
            key: metrics[key]
            for key in EvalReportSummary.model_fields
            if key in metrics
        },
    )


async def _counts(session: SessionDep, ids: list[int]) -> dict[int, tuple[int, int]]:
    rows = await session.execute(
        select(
            EvalCaseRecord.report_id,
            func.count(),
            func.count().filter(EvalCaseRecord.verdict == "fail"),
        )
        .where(EvalCaseRecord.report_id.in_(ids))
        .group_by(EvalCaseRecord.report_id)
    )
    return {report_id: (total, failed) for report_id, total, failed in rows}


async def _report(session: SessionDep, report_id: int) -> EvalReportSummary:
    record = await session.get(EvalReportRecord, report_id)
    if record is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown evaluation report")
    total, failed = (await _counts(session, [report_id])).get(report_id, (0, 0))
    return _summary(record, total, failed)


@router.get("")
async def list_reports(
    _admin: AdminDep, session: SessionDep
) -> list[EvalReportSummary]:
    """Imported reports, newest first."""
    records = (
        await session.scalars(
            select(EvalReportRecord)
            .order_by(EvalReportRecord.imported_at.desc(), EvalReportRecord.id.desc())
            .limit(RECENT_REPORTS)
        )
    ).all()
    counts = await _counts(session, [record.id for record in records])
    return [_summary(record, *counts.get(record.id, (0, 0))) for record in records]


@router.get("/{report_id}")
async def report_detail(
    report_id: int,
    _admin: AdminDep,
    session: SessionDep,
    verdict: Annotated[Literal["pass", "fail"] | None, Query()] = None,
) -> EvalReportDetail:
    """One report and its case verdicts, failures first."""
    summary = await _report(session, report_id)
    query = select(EvalCaseRecord).where(EvalCaseRecord.report_id == report_id)
    if verdict is not None:
        query = query.where(EvalCaseRecord.verdict == verdict)
    cases = await session.scalars(
        query.order_by(
            EvalCaseRecord.verdict.asc(),  # "fail" sorts before "pass"
            EvalCaseRecord.scenario_id,
            EvalCaseRecord.district_id,
            EvalCaseRecord.hazard,
        ).limit(MAX_CASES)
    )
    return EvalReportDetail(
        report=summary,
        cases=[EvalCase.model_validate(case, from_attributes=True) for case in cases],
    )
