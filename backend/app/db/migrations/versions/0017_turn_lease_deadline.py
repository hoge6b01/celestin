"""Bound the lifetime of a renewable tutor-turn lease.

Revision ID: 0017
Revises: 0016
"""
from alembic import op
import sqlalchemy as sa

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("conversation_turn_leases", sa.Column("max_expires_at", sa.DateTime(timezone=True), nullable=True))
    # Existing leases may expire as already scheduled; never extend them during migration.
    op.execute("UPDATE conversation_turn_leases SET max_expires_at = expires_at")
    with op.batch_alter_table("conversation_turn_leases") as batch:
        batch.alter_column("max_expires_at", existing_type=sa.DateTime(timezone=True), nullable=False)


def downgrade() -> None:
    with op.batch_alter_table("conversation_turn_leases") as batch:
        batch.drop_column("max_expires_at")
