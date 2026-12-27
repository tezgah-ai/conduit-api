"""read_later tablosu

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
    op.create_table(
        "read_later",
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("article_id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("user_id", "article_id", name="read_later_pkey"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name="read_later_user_id_fkey", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["article_id"], ["articles.id"], name="read_later_article_id_fkey", ondelete="CASCADE"
        ),
    )
    op.create_index("ix_read_later_article_id", "read_later", ["article_id"])


def downgrade() -> None:
    op.drop_table("read_later")
