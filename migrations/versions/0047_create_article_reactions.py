"""article_reactions tablosu

Revision ID: 0047
Revises: 0046
"""
from alembic import op
import sqlalchemy as sa

revision = "0047"
down_revision = "0046"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "article_reactions",
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("article_id", sa.Integer(), nullable=False),
        sa.Column("type", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("user_id", "article_id", name="article_reactions_pkey"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name="article_reactions_user_id_fkey", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["article_id"], ["articles.id"], name="article_reactions_article_id_fkey", ondelete="CASCADE"
        ),
        sa.CheckConstraint("type IN ('funny', 'thought', 'surprised', 'moved')", name="ck_article_reactions_type"),
    )
    op.create_index("ix_article_reactions_article_id", "article_reactions", ["article_id"])


def downgrade() -> None:
    op.drop_table("article_reactions")
