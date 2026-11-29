"""Revision exercise results and versioned review overrides.

Revision ID: 0016
Revises: 0015
"""
from alembic import op
import sqlalchemy as sa

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "exercise_results",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("submission_id", sa.String(32), sa.ForeignKey("answer_submissions.id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("user_id", sa.String(32), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("course_id", sa.String(32), sa.ForeignKey("courses.id", ondelete="CASCADE"), nullable=False),
        sa.Column("chapter_id", sa.String(32), sa.ForeignKey("chapters.id", ondelete="CASCADE"), nullable=False),
        sa.Column("section_id", sa.String(40), nullable=False),
        sa.Column("conversation_id", sa.String(32), sa.ForeignKey("conversations.id", ondelete="SET NULL")),
        sa.Column("exercise_ref", sa.String(24)),
        sa.Column("task", sa.JSON(), nullable=True),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("verdict", sa.String(20), nullable=False),
        sa.Column("basis", sa.String(8), nullable=False),
        sa.Column("content_version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("verdict in ('correct','incorrect','precision','unit_differs','form_differs')", name="ck_exercise_results_verdict"),
        sa.CheckConstraint("(exercise_ref IS NULL) != (task IS NULL)", name="ck_exercise_results_identity"),
    )
    op.create_index("ix_exercise_results_user_course", "exercise_results", ["user_id", "course_id"])
    op.create_table(
        "exercise_label_overrides",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("user_id", sa.String(32), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("course_id", sa.String(32), sa.ForeignKey("courses.id", ondelete="CASCADE"), nullable=False),
        sa.Column("chapter_id", sa.String(32), sa.ForeignKey("chapters.id", ondelete="CASCADE"), nullable=False),
        sa.Column("content_version", sa.Integer(), nullable=False),
        sa.Column("exercise_ref", sa.String(24), nullable=False),
        sa.Column("review", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("user_id", "chapter_id", "content_version", "exercise_ref", name="uq_exercise_label_override"),
    )
    op.create_index("ix_exercise_label_overrides_user_course", "exercise_label_overrides", ["user_id", "course_id"])


def downgrade() -> None:
    op.drop_index("ix_exercise_label_overrides_user_course", table_name="exercise_label_overrides")
    op.drop_table("exercise_label_overrides")
    op.drop_index("ix_exercise_results_user_course", table_name="exercise_results")
    op.drop_table("exercise_results")
