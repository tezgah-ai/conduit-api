"""article_notes tablosu

Revision ID: 0035
Revises: 0034
"""
from alembic import op
import sqlalchemy as sa

revision = "0035"
down_revision = "0034"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "article_notes",
        sa.Column("user_id", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("article_id", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("user_id", "article_id", name="article_notes_pkey"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name="article_notes_user_id_fkey", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["article_id"], ["articles.id"], name="article_notes_article_id_fkey", ondelete="CASCADE"
        ),
    )
    op.create_index("ix_article_notes_article_id", "article_notes", ["article_id"])


def downgrade() -> None:
    op.drop_table("article_notes")
