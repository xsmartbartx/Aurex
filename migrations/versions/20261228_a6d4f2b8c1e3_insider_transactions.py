"""insider transactions (SEC Form 4)

Revision ID: a6d4f2b8c1e3
Revises: f3b8d2a6c9e4
"""

import sqlalchemy as sa
from alembic import op

revision = "a6d4f2b8c1e3"
down_revision = "f3b8d2a6c9e4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("entities", sa.Column("insiders_synced_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("entities", sa.Column("insiders_since", sa.Date(), nullable=True))
    op.create_table(
        "insider_filings",
        sa.Column("entity_id", sa.UUID(), nullable=False),
        sa.Column("dataset_id", sa.UUID(), nullable=False),
        sa.Column("accession", sa.String(length=30), nullable=False),
        sa.Column("about_company", sa.Boolean(), nullable=False),
        sa.Column("form", sa.String(length=12), nullable=False),
        sa.Column("filed_on", sa.Date(), nullable=False),
        sa.Column("filed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("url", sa.String(length=600), nullable=True),
        sa.Column("owner_key", sa.String(length=40), nullable=False),
        sa.Column("owner_name", sa.String(length=200), nullable=False),
        sa.Column("joint_owners", sa.Integer(), nullable=False),
        sa.Column("is_director", sa.Boolean(), nullable=False),
        sa.Column("is_officer", sa.Boolean(), nullable=False),
        sa.Column("is_ten_percent_owner", sa.Boolean(), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("planned", sa.Boolean(), nullable=True),
        sa.Column("amends", sa.Date(), nullable=True),
        sa.Column("ingested_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(
            ["dataset_id"], ["datasets.id"], name=op.f("fk_insider_filings_dataset_id_datasets")
        ),
        sa.ForeignKeyConstraint(
            ["entity_id"], ["entities.id"], name=op.f("fk_insider_filings_entity_id_entities"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_insider_filings")),
        sa.UniqueConstraint("entity_id", "accession", name=op.f("uq_insider_filings_entity_id")),
    )
    op.create_index("ix_insider_filings_entity_filed", "insider_filings", ["entity_id", "filed_on"])
    op.create_table(
        "insider_transactions",
        sa.Column("filing_id", sa.UUID(), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("security", sa.String(length=200), nullable=False),
        sa.Column("traded_on", sa.Date(), nullable=False),
        sa.Column("code", sa.String(length=1), nullable=False),
        sa.Column("acquired", sa.Boolean(), nullable=False),
        sa.Column("shares", sa.Numeric(precision=30, scale=6), nullable=False),
        sa.Column("price", sa.Numeric(precision=30, scale=6), nullable=True),
        sa.Column("shares_after", sa.Numeric(precision=30, scale=6), nullable=True),
        sa.Column("direct", sa.Boolean(), nullable=False),
        sa.ForeignKeyConstraint(
            ["filing_id"],
            ["insider_filings.id"],
            name=op.f("fk_insider_transactions_filing_id_insider_filings"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("filing_id", "ordinal", name=op.f("pk_insider_transactions")),
    )


def downgrade() -> None:
    op.drop_table("insider_transactions")
    op.drop_index("ix_insider_filings_entity_filed", table_name="insider_filings")
    op.drop_table("insider_filings")
    op.drop_column("entities", "insiders_since")
    op.drop_column("entities", "insiders_synced_at")
