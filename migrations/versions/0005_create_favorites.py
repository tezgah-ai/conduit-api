"""favorites tablosu

Revision ID: 0005
Revises: 0004
"""
from alembic import op
import sqlalchemy as sa

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "favorites",
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("article_id", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("user_id", "article_id", name="favorites_pkey"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name="favorites_user_id_fkey"),
        sa.ForeignKeyConstraint(
            ["article_id"], ["articles.id"], name="favorites_article_id_fkey", ondelete="CASCADE"
        ),
    )
    op.create_index("ix_favorites_article_id", "favorites", ["article_id"])


def downgrade() -> None:
    op.drop_table("favorites")
