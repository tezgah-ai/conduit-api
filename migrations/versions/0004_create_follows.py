"""follows tablosu

Revision ID: 0004
Revises: 0003
"""
from alembic import op
import sqlalchemy as sa

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "follows",
        sa.Column("follower_id", sa.Integer(), nullable=False),
        sa.Column("followed_id", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("follower_id", "followed_id", name="follows_pkey"),
        sa.ForeignKeyConstraint(["follower_id"], ["users.id"], name="follows_follower_id_fkey"),
        sa.ForeignKeyConstraint(["followed_id"], ["users.id"], name="follows_followed_id_fkey"),
    )


def downgrade() -> None:
    op.drop_table("follows")
