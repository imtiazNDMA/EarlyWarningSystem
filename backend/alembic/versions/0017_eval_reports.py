"""Store imported evaluation reports and their case verdicts.

Revision ID: 0017
Revises: 0016
Create Date: 2026-12-15
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0017"
down_revision: str | None = "0016"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "eval_reports",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("content_sha256", sa.String(64), nullable=False, unique=True),
        sa.Column("report_version", sa.Integer(), nullable=False),
        sa.Column("system", sa.String(40), nullable=False),
        sa.Column("scenario_set", sa.String(80), nullable=False),
        sa.Column("scenarios_sha256", sa.String(64), nullable=False),
        sa.Column("rules_sha256", sa.String(64), nullable=False),
        sa.Column("prompts_sha256", sa.String(64), nullable=True),
        sa.Column("imported_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("metrics", JSONB(), nullable=False),
    )
    op.create_table(
        "eval_cases",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column(
            "report_id",
            sa.BigInteger(),
            sa.ForeignKey("eval_reports.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("scenario_id", sa.String(80), nullable=False),
        sa.Column("district_id", sa.String(80), nullable=False),
        sa.Column("hazard", sa.String(40), nullable=False),
        sa.Column("verdict", sa.String(10), nullable=False),
        sa.Column("reason", sa.String(20), nullable=True),
        sa.Column("expected_severity", sa.String(20), nullable=True),
        sa.Column("predicted_severity", sa.String(20), nullable=True),
        sa.Column("wording_ok", sa.Boolean(), nullable=True),
    )
    op.create_index("ix_eval_cases_report_id", "eval_cases", ["report_id"])


def downgrade() -> None:
    op.drop_table("eval_cases")
    op.drop_table("eval_reports")
