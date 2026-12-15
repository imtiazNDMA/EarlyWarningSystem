"""Record the failing stage and evidence ids of an evaluation case.

Revision ID: 0018
Revises: 0017
Create Date: 2026-12-15
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0018"
down_revision: str | None = "0017"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Behaviour reasons run longer than screening ones
    op.alter_column("eval_cases", "reason", type_=sa.String(40), existing_nullable=True)
    op.add_column("eval_cases", sa.Column("stage", sa.String(20), nullable=True))
    op.add_column(
        "eval_cases",
        sa.Column("evidence_ids", JSONB(), nullable=False, server_default="[]"),
    )


def downgrade() -> None:
    op.alter_column("eval_cases", "reason", type_=sa.String(20), existing_nullable=True)
    op.drop_column("eval_cases", "evidence_ids")
    op.drop_column("eval_cases", "stage")
