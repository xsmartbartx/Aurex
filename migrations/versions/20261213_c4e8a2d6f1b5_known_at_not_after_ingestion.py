"""known_at not after ingestion

A first version's known_at was the estimated publication time even when that lay after the moment the value was
stored, so values fetched on their own day were dated in the future and hidden from "as of now" reads. Storage now
caps the estimate at the time of storing; this corrects rows stored before.

Revision ID: c4e8a2d6f1b5
Revises: b7c2e1f4a9d3
"""

from alembic import op

revision = "c4e8a2d6f1b5"
down_revision = "b7c2e1f4a9d3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("UPDATE observations SET known_at = ingested_at WHERE known_at > ingested_at")


def downgrade() -> None:
    pass  # the original estimates are not kept; they were later than the facts allow
