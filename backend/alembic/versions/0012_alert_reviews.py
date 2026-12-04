"""Alerts wait for a reviewer: review records, and no unapproved active alert.

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-04
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "alert_reviews",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column(
            "alert_id", sa.BigInteger(), sa.ForeignKey("alerts.id"), nullable=False
        ),
        sa.Column(
            "reviewer_id", sa.BigInteger(), sa.ForeignKey("users.id"), nullable=False
        ),
        sa.Column("action", sa.String(20), nullable=False),
        sa.Column("reason_category", sa.String(30), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "action IN ('approve', 'reject', 'request_revision')",
            name="ck_alert_reviews_action",
        ),
    )
    op.create_index("ix_alert_reviews_alert_id", "alert_reviews", ["alert_id"])
    op.execute(
        """
        CREATE FUNCTION alert_reviews_append_only() RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'alert_reviews is append-only';
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        """
        CREATE TRIGGER alert_reviews_append_only
        BEFORE UPDATE OR DELETE ON alert_reviews
        FOR EACH ROW EXECUTE FUNCTION alert_reviews_append_only()
        """
    )
    # Nothing stays public without an approval: alerts made active by the
    # verifier alone go back to the queue
    op.execute("UPDATE alerts SET status = 'pending_review' WHERE status = 'active'")


def downgrade() -> None:
    op.execute("UPDATE alerts SET status = 'active' WHERE status = 'pending_review'")
    op.drop_table("alert_reviews")
    op.execute("DROP FUNCTION alert_reviews_append_only()")
