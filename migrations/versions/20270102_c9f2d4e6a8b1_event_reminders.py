"""reminders before calendar events

Revision ID: c9f2d4e6a8b1
Revises: b7e3c9a1d5f8
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "c9f2d4e6a8b1"
down_revision = "b7e3c9a1d5f8"
branch_labels = None
depends_on = None

INSIDER = "condition IN ('insider_purchase', 'insider_sale')"
NO_SERIES = "condition IN ('insider_purchase', 'insider_sale', 'event')"


def _subject(without_series: str) -> None:
    op.drop_constraint(op.f("ck_alert_rules_subject"), "alert_rules", type_="check")
    op.create_check_constraint(
        op.f("ck_alert_rules_subject"), "alert_rules", f"(series_id IS NULL) = ({without_series})"
    )


def upgrade() -> None:
    op.add_column("alert_rules", sa.Column("topic", sa.String(length=60), nullable=True))
    op.add_column("alert_rules", sa.Column("timezone", sa.String(length=64), server_default="UTC", nullable=False))
    op.add_column("alert_rules", sa.Column("reminded", postgresql.JSONB(), server_default="{}", nullable=False))
    _subject(NO_SERIES)
    op.create_check_constraint(
        op.f("ck_alert_rules_topic"), "alert_rules", "(topic IS NOT NULL) = (condition = 'event')"
    )


def downgrade() -> None:
    op.execute("DELETE FROM alert_rules WHERE condition = 'event'")
    op.drop_constraint(op.f("ck_alert_rules_topic"), "alert_rules", type_="check")
    _subject(INSIDER)
    op.drop_column("alert_rules", "reminded")
    op.drop_column("alert_rules", "timezone")
    op.drop_column("alert_rules", "topic")
