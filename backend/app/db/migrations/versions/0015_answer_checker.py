"""Answer-checker presentations and submissions.

Revision ID: 0015
Revises: 0014
"""
from alembic import op
import sqlalchemy as sa

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "exercise_presentations",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("user_id", sa.String(32), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("course_id", sa.String(32), sa.ForeignKey("courses.id", ondelete="CASCADE"), nullable=False),
        sa.Column("chapter_id", sa.String(32), sa.ForeignKey("chapters.id", ondelete="CASCADE"), nullable=False),
        sa.Column("section_id", sa.String(40), nullable=False),
        sa.Column("mode", sa.String(12), nullable=False),
        sa.Column("content_version", sa.Integer(), nullable=False),
        sa.Column("conversation_id", sa.String(32), sa.ForeignKey("conversations.id", ondelete="SET NULL")),
        sa.Column("binding", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("mode in ('parcours','revision')", name="ck_exercise_presentations_mode"),
        sa.CheckConstraint("status in ('material','agrees','computed')", name="ck_exercise_presentations_status"),
    )
    op.create_index("ix_exercise_presentations_user_chapter", "exercise_presentations", ["user_id", "chapter_id"])
    op.create_index("ix_exercise_presentations_conversation", "exercise_presentations", ["conversation_id"])
    op.create_table(
        "answer_submissions",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("user_id", sa.String(32), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("presentation_id", sa.String(32), sa.ForeignKey("exercise_presentations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("request_id", sa.String(64), nullable=False),
        sa.Column("source", sa.String(8), nullable=False),
        sa.Column("answer", sa.String(200), nullable=False),
        sa.Column("verdict", sa.String(20), nullable=False),
        sa.Column("basis", sa.String(8), nullable=False),
        sa.Column("reason", sa.String(64)),
        sa.Column("expected", sa.String(200)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("user_id", "request_id", name="uq_answer_submissions_user_request"),
        sa.CheckConstraint("source in ('card','choice')", name="ck_answer_submissions_source"),
        sa.CheckConstraint("length(answer) between 1 and 200", name="ck_answer_submissions_answer_length"),
        sa.CheckConstraint("verdict in ('correct','incorrect','unreadable','precision','unit_differs','form_differs','form_unchecked','undecided')", name="ck_answer_submissions_verdict"),
        sa.CheckConstraint("basis in ('material','computed','both')", name="ck_answer_submissions_basis"),
    )
    op.create_index("ix_answer_submissions_presentation", "answer_submissions", ["presentation_id"])
    op.create_table(
        "conversation_turn_leases",
        sa.Column("conversation_id", sa.String(32), sa.ForeignKey("conversations.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("token", sa.String(32), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("max_expires_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("conversation_turn_leases")
    op.drop_index("ix_answer_submissions_presentation", table_name="answer_submissions")
    op.drop_table("answer_submissions")
    op.drop_index("ix_exercise_presentations_conversation", table_name="exercise_presentations")
    op.drop_index("ix_exercise_presentations_user_chapter", table_name="exercise_presentations")
    op.drop_table("exercise_presentations")
