"""alerts on insider transactions

Revision ID: b7e3c9a1d5f8
Revises: a6d4f2b8c1e3
"""

import sqlalchemy as sa
from alembic import op

revision = "b7e3c9a1d5f8"
down_revision = "a6d4f2b8c1e3"
branch_labels = None
depends_on = None

INSIDER = "condition IN ('insider_purchase', 'insider_sale')"


def upgrade() -> None:
    op.alter_column("alert_rules", "series_id", existing_type=sa.UUID(), nullable=True)
    op.add_column("alert_rules", sa.Column("entity_id", sa.UUID(), nullable=True))
    op.add_column("alert_rules", sa.Column("planned", sa.Boolean(), server_default=sa.true(), nullable=False))
    op.create_foreign_key(
        op.f("fk_alert_rules_entity_id_entities"),
        "alert_rules",
        "entities",
        ["entity_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_index(op.f("ix_alert_rules_entity_id"), "alert_rules", ["entity_id"])
    op.create_check_constraint(op.f("ck_alert_rules_subject"), "alert_rules", f"(series_id IS NULL) = ({INSIDER})")
    op.add_column("insider_filings", sa.Column("alerts_checked_at", sa.DateTime(timezone=True), nullable=True))
    # What is stored already is history: no alert is sent about it.
    op.execute("UPDATE insider_filings SET alerts_checked_at = now()")
    op.create_index(
        "ix_insider_filings_unchecked",
        "insider_filings",
        ["entity_id"],
        postgresql_where=sa.text("alerts_checked_at IS NULL"),
    )


def downgrade() -> None:
    op.drop_index("ix_insider_filings_unchecked", table_name="insider_filings")
    op.drop_column("insider_filings", "alerts_checked_at")
    op.execute(f"DELETE FROM alert_rules WHERE {INSIDER}")
    op.drop_constraint(op.f("ck_alert_rules_subject"), "alert_rules", type_="check")
    op.drop_index(op.f("ix_alert_rules_entity_id"), table_name="alert_rules")
    op.drop_constraint(op.f("fk_alert_rules_entity_id_entities"), "alert_rules", type_="foreignkey")
    op.drop_column("alert_rules", "planned")
    op.drop_column("alert_rules", "entity_id")
    op.alter_column("alert_rules", "series_id", existing_type=sa.UUID(), nullable=False)
