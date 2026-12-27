"""comments.parent_id kolonu

Revision ID: 0019
Revises: 0018
"""
from alembic import op
import sqlalchemy as sa

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Mevcut yorumlar üst yorumsuz kalır.
    op.add_column("comments", sa.Column("parent_id", sa.Integer(), nullable=True))
    op.create_foreign_key(
        "comments_parent_id_fkey", "comments", "comments", ["parent_id"], ["id"], ondelete="SET NULL"
    )
    op.create_index("ix_comments_parent_id", "comments", ["parent_id"])


def downgrade() -> None:
    op.drop_index("ix_comments_parent_id", table_name="comments")
    op.drop_constraint("comments_parent_id_fkey", "comments", type_="foreignkey")
    op.drop_column("comments", "parent_id")
