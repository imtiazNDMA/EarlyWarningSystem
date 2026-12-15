"""Stored evaluation reports and their per-case verdicts."""

import datetime as dt
from typing import Any

from sqlalchemy import BigInteger, Boolean, DateTime, ForeignKey, Identity, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from ews.core.db import Base


class EvalReportRecord(Base):
    """One imported report. The digest of its content makes an import idempotent."""

    __tablename__ = "eval_reports"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    content_sha256: Mapped[str] = mapped_column(String(64), unique=True)
    report_version: Mapped[int] = mapped_column()
    system: Mapped[str] = mapped_column(String(40))
    scenario_set: Mapped[str] = mapped_column(String(80))
    scenarios_sha256: Mapped[str] = mapped_column(String(64))
    rules_sha256: Mapped[str] = mapped_column(String(64))
    prompts_sha256: Mapped[str | None] = mapped_column(String(64))
    imported_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    # Every aggregate field of the report, as imported; the cases are rows below
    metrics: Mapped[dict[str, Any]] = mapped_column(JSONB)


class EvalCaseRecord(Base):
    """The verdict on one hazard of one district in one scenario."""

    __tablename__ = "eval_cases"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    report_id: Mapped[int] = mapped_column(
        ForeignKey("eval_reports.id", ondelete="CASCADE"), index=True
    )
    scenario_id: Mapped[str] = mapped_column(String(80))
    district_id: Mapped[str] = mapped_column(String(80))
    hazard: Mapped[str] = mapped_column(String(40))
    verdict: Mapped[str] = mapped_column(String(10))
    reason: Mapped[str | None] = mapped_column(String(40))
    expected_severity: Mapped[str | None] = mapped_column(String(20))
    predicted_severity: Mapped[str | None] = mapped_column(String(20))
    wording_ok: Mapped[bool | None] = mapped_column(Boolean)
    # Behaviour reports: the first stage that failed, and the snapshot ids it concerns
    stage: Mapped[str | None] = mapped_column(String(20))
    evidence_ids: Mapped[list[int]] = mapped_column(JSONB, default=list)
