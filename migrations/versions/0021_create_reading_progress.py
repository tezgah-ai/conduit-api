"""reading_progress tablosu

Revision ID: 0021
Revises: 0020
"""
from alembic import op
import sqlalchemy as sa

revision = "0021"
down_revision = "0020"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "reading_progress",
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("article_id", sa.Integer(), nullable=False),
        sa.Column("progress", sa.SmallInteger(), nullable=False),
        sa.PrimaryKeyConstraint("user_id", "article_id", name="reading_progress_pkey"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name="reading_progress_user_id_fkey", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["article_id"], ["articles.id"], name="reading_progress_article_id_fkey", ondelete="CASCADE"
        ),
        sa.CheckConstraint("progress BETWEEN 1 AND 100", name="reading_progress_progress_check"),
    )
    op.create_index("ix_reading_progress_article_id", "reading_progress", ["article_id"])


def downgrade() -> None:
    op.drop_table("reading_progress")
