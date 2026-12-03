"""Allow at most one running cycle.

The run record is the lock: a second run cannot be inserted while one is
running. Runs left running by an earlier crash are failed first, or the index
could not be built.

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-03
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        "UPDATE runs SET status = 'failed', finished_at = now(), "
        "error = 'interrupted: still running when migration 0009 was applied' "
        "WHERE status = 'running'"
    )
    op.create_index(
        "uq_runs_one_running",
        "runs",
        ["status"],
        unique=True,
        postgresql_where=sa.text("status = 'running'"),
    )


def downgrade() -> None:
    op.drop_index("uq_runs_one_running", table_name="runs")
