"""Record each physical request made for a model call, and its slot wait.

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-07
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0015"
down_revision: str | None = "0014"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Null for calls stored before the wait was measured
    op.add_column("llm_calls", sa.Column("slot_wait_ms", sa.Integer(), nullable=True))
    op.create_index("ix_llm_calls_at", "llm_calls", ["at"])
    op.create_table(
        "llm_attempts",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column(
            "call_id",
            sa.BigInteger(),
            sa.ForeignKey("llm_calls.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("outcome", sa.String(20), nullable=False),
        sa.Column("status_code", sa.Integer(), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=False),
        sa.Column("prompt_tokens", sa.Integer(), nullable=True),
        sa.Column("completion_tokens", sa.Integer(), nullable=True),
    )
    op.create_index("ix_llm_attempts_call_id", "llm_attempts", ["call_id"])


def downgrade() -> None:
    op.drop_table("llm_attempts")
    op.drop_index("ix_llm_calls_at", "llm_calls")
    op.drop_column("llm_calls", "slot_wait_ms")
