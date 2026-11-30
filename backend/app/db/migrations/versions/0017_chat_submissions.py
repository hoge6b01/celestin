"""Chat provenance on answer submissions.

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
    with op.batch_alter_table("answer_submissions") as batch:
        batch.add_column(sa.Column("message_id", sa.String(64), nullable=True))
        batch.create_check_constraint("ck_answer_submissions_message_id_length", "message_id IS NULL OR length(message_id) <= 64")
        batch.drop_constraint("ck_answer_submissions_source", type_="check")
        batch.create_check_constraint("ck_answer_submissions_source", "source in ('card','choice','chat')")


def downgrade() -> None:
    # SQLite migrations disable foreign keys during table rebuilds; remove the
    # dependent results explicitly on every dialect before removing chat rows.
    op.execute("DELETE FROM exercise_results WHERE submission_id IN (SELECT id FROM answer_submissions WHERE source = 'chat')")
    op.execute("DELETE FROM answer_submissions WHERE source = 'chat'")
    with op.batch_alter_table("answer_submissions") as batch:
        batch.drop_constraint("ck_answer_submissions_source", type_="check")
        batch.create_check_constraint("ck_answer_submissions_source", "source in ('card','choice')")
        batch.drop_constraint("ck_answer_submissions_message_id_length", type_="check")
        batch.drop_column("message_id")
