"""Alert times and versions: forecast issue, effective, onset and expiry times.

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-04
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0013"
down_revision: str | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TZ = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.add_column("alerts", sa.Column("forecast_issued_at", TZ, nullable=True))
    op.add_column("alerts", sa.Column("effective_at", TZ, nullable=True))
    op.add_column("alerts", sa.Column("onset_at", TZ, nullable=True))
    op.add_column("alerts", sa.Column("expires_at", TZ, nullable=True))
    op.add_column("alerts", sa.Column("version", sa.Integer(), nullable=True))
    # Existing alerts: the window from their dates in PKT, the forecast time
    # from their evidence's snapshot, effective when a reviewer approved them,
    # and their version from how many alerts they replace
    op.execute(
        """
        UPDATE alerts SET
            onset_at = onset::timestamp AT TIME ZONE 'Asia/Karachi',
            expires_at = (expires + 1)::timestamp AT TIME ZONE 'Asia/Karachi',
            forecast_issued_at = (
                SELECT fetched_at FROM source_snapshots
                WHERE id = (alerts.evidence -> 0 ->> 'snapshot_id')::bigint
            ),
            effective_at = (
                SELECT min(at) FROM alert_reviews
                WHERE alert_id = alerts.id AND action = 'approve'
            )
        """
    )
    op.execute(
        """
        WITH RECURSIVE chain(id, version) AS (
            SELECT id, 1 FROM alerts WHERE supersedes_id IS NULL
            UNION ALL
            SELECT a.id, chain.version + 1
            FROM alerts a JOIN chain ON a.supersedes_id = chain.id
        )
        UPDATE alerts SET version = chain.version FROM chain WHERE alerts.id = chain.id
        """
    )
    for column in ("onset_at", "expires_at", "version"):
        op.alter_column("alerts", column, nullable=False)


def downgrade() -> None:
    for column in (
        "version",
        "expires_at",
        "onset_at",
        "effective_at",
        "forecast_issued_at",
    ):
        op.drop_column("alerts", column)
