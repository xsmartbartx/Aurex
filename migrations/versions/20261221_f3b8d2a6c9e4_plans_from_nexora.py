"""plans come from NEXORA: workspaces are linked to a NEXORA organization, and plans are stored per organization

The payment provider's columns on tenants and the billing_events table are no longer used. They are left in place,
so the previous version still runs against this schema.

Revision ID: f3b8d2a6c9e4
Revises: e5a7c3b9d1f2
"""

import sqlalchemy as sa
from alembic import op

revision = "f3b8d2a6c9e4"
down_revision = "e5a7c3b9d1f2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("tenants", sa.Column("nexora_org_id", sa.String(length=80), nullable=True))
    op.create_unique_constraint(op.f("uq_tenants_nexora_org_id"), "tenants", ["nexora_org_id"])
    op.create_table(
        "nexora_org_plans",
        sa.Column("org_id", sa.String(length=80), nullable=False),
        sa.Column("plan", sa.String(length=30), nullable=False),
        sa.Column("as_of", sa.BigInteger(), nullable=False),
        sa.Column("current_period_end", sa.DateTime(timezone=True), nullable=True),
        sa.Column("complimentary", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.PrimaryKeyConstraint("org_id", name=op.f("pk_nexora_org_plans")),
    )
    # No policy on purpose: the application role sees no rows; the owner (system session) is not subject to it.
    op.execute("ALTER TABLE nexora_org_plans ENABLE ROW LEVEL SECURITY")


def downgrade() -> None:
    op.drop_table("nexora_org_plans")
    op.drop_constraint(op.f("uq_tenants_nexora_org_id"), "tenants", type_="unique")
    op.drop_column("tenants", "nexora_org_id")
