"""comment_likes tablosu

Revision ID: 0024
Revises: 0023
"""
from alembic import op
import sqlalchemy as sa

revision = "0024"
down_revision = "0023"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "comment_likes",
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("comment_id", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("user_id", "comment_id", name="comment_likes_pkey"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name="comment_likes_user_id_fkey", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["comment_id"], ["comments.id"], name="comment_likes_comment_id_fkey", ondelete="CASCADE"
        ),
    )
    op.create_index("ix_comment_likes_comment_id", "comment_likes", ["comment_id"])


def downgrade() -> None:
    op.drop_table("comment_likes")
