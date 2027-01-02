"""company filings by event, and alerts on them

Revision ID: d5a8e1f7c3b2
Revises: c9f2d4e6a8b1
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "d5a8e1f7c3b2"
down_revision = "c9f2d4e6a8b1"
branch_labels = None
depends_on = None


def _conditions(without_series: str, with_topic: str) -> None:
    op.drop_constraint(op.f("ck_alert_rules_subject"), "alert_rules", type_="check")
    op.drop_constraint(op.f("ck_alert_rules_topic"), "alert_rules", type_="check")
    op.create_check_constraint(
        op.f("ck_alert_rules_subject"), "alert_rules", f"(series_id IS NULL) = (condition IN ({without_series}))"
    )
    op.create_check_constraint(op.f("ck_alert_rules_topic"), "alert_rules", f"(topic IS NOT NULL) = ({with_topic})")


def upgrade() -> None:
    op.add_column("entities", sa.Column("filings_synced_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("entities", sa.Column("filings_since", sa.Date(), nullable=True))
    op.create_table(
        "company_filings",
        sa.Column("entity_id", sa.UUID(), nullable=False),
        sa.Column("dataset_id", sa.UUID(), nullable=False),
        sa.Column("accession", sa.String(length=30), nullable=False),
        sa.Column("form", sa.String(length=24), nullable=False),
        sa.Column("items", postgresql.ARRAY(sa.String(length=8)), nullable=False),
        sa.Column("filed_on", sa.Date(), nullable=False),
        sa.Column("filed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("report_date", sa.Date(), nullable=True),
        sa.Column("url", sa.String(length=600), nullable=True),
        sa.Column("holder", sa.String(length=200), nullable=False),
        sa.Column("holder_key", sa.String(length=40), nullable=False),
        sa.Column("joint_holders", sa.Integer(), nullable=False),
        sa.Column("share_class", sa.String(length=120), nullable=False),
        sa.Column("percent", sa.Numeric(precision=7, scale=4), nullable=True),
        sa.Column("shares", sa.Numeric(precision=30, scale=6), nullable=True),
        sa.Column("held_on", sa.Date(), nullable=True),
        sa.Column("ingested_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("alerts_checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(["dataset_id"], ["datasets.id"], name=op.f("fk_company_filings_dataset_id_datasets")),
        sa.ForeignKeyConstraint(
            ["entity_id"], ["entities.id"], name=op.f("fk_company_filings_entity_id_entities"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_company_filings")),
        sa.UniqueConstraint("entity_id", "accession", name=op.f("uq_company_filings_entity_id")),
    )
    op.create_index("ix_company_filings_entity_filed", "company_filings", ["entity_id", "filed_on"])
    op.create_index(
        "ix_company_filings_unchecked",
        "company_filings",
        ["entity_id"],
        postgresql_where=sa.text("alerts_checked_at IS NULL"),
    )
    _conditions("'insider_purchase', 'insider_sale', 'event', 'filing'", "condition IN ('event', 'filing')")


def downgrade() -> None:
    op.execute("DELETE FROM alert_rules WHERE condition = 'filing'")
    _conditions("'insider_purchase', 'insider_sale', 'event'", "condition = 'event'")
    op.drop_index("ix_company_filings_unchecked", table_name="company_filings")
    op.drop_index("ix_company_filings_entity_filed", table_name="company_filings")
    op.drop_table("company_filings")
    op.drop_column("entities", "filings_since")
    op.drop_column("entities", "filings_synced_at")
