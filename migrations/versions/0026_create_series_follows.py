"""series_follows tablosu

Revision ID: 0026
Revises: 0025
"""
from alembic import op
import sqlalchemy as sa

revision = "0026"
down_revision = "0025"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "series_follows",
        sa.Column("follower_id", sa.Integer(), nullable=False),
        sa.Column("author_id", sa.Integer(), nullable=False),
        sa.Column("series_key", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("follower_id", "author_id", "series_key", name="series_follows_pkey"),
        sa.ForeignKeyConstraint(
            ["follower_id"], ["users.id"], name="series_follows_follower_id_fkey", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["author_id"], ["users.id"], name="series_follows_author_id_fkey", ondelete="CASCADE"),
    )
    op.create_index("ix_series_follows_author_id_series_key", "series_follows", ["author_id", "series_key"])


def downgrade() -> None:
    op.drop_table("series_follows")
