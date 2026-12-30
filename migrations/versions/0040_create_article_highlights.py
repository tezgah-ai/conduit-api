"""article_highlights tablosu

Revision ID: 0040
Revises: 0039
"""
from alembic import op
import sqlalchemy as sa

revision = "0040"
down_revision = "0039"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "article_highlights",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("article_id", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("occurrence", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="article_highlights_pkey"),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name="article_highlights_user_id_fkey", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["article_id"], ["articles.id"], name="article_highlights_article_id_fkey", ondelete="CASCADE"
        ),
    )
    op.create_index("ix_article_highlights_user_id_article_id", "article_highlights", ["user_id", "article_id"])
    op.create_index("ix_article_highlights_article_id", "article_highlights", ["article_id"])


def downgrade() -> None:
    op.drop_table("article_highlights")
