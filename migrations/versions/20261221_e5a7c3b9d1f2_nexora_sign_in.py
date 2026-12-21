"""sign-in with a NEXORA account

Revision ID: e5a7c3b9d1f2
Revises: d9f1b3c7e2a4
"""

import sqlalchemy as sa
from alembic import op

revision = "e5a7c3b9d1f2"
down_revision = "d9f1b3c7e2a4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("nexora_user_id", sa.String(length=64), nullable=True))
    op.create_unique_constraint(op.f("uq_users_nexora_user_id"), "users", ["nexora_user_id"])
    op.create_table(
        "nexora_sign_in_tokens",
        sa.Column("jti", sa.String(length=100), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("jti", name=op.f("pk_nexora_sign_in_tokens")),
    )
    op.create_index(op.f("ix_nexora_sign_in_tokens_expires_at"), "nexora_sign_in_tokens", ["expires_at"], unique=False)
    # No policy on purpose: the application role sees no rows; the owner (system session) is not subject to it.
    op.execute("ALTER TABLE nexora_sign_in_tokens ENABLE ROW LEVEL SECURITY")


def downgrade() -> None:
    op.drop_index(op.f("ix_nexora_sign_in_tokens_expires_at"), table_name="nexora_sign_in_tokens")
    op.drop_table("nexora_sign_in_tokens")
    op.drop_constraint(op.f("uq_users_nexora_user_id"), "users", type_="unique")
    op.drop_column("users", "nexora_user_id")
