"""tag_follows tablosu

Revision ID: 0028
Revises: 0027
"""
from alembic import op
import sqlalchemy as sa

revision = "0028"
down_revision = "0027"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "tag_follows",
        sa.Column("follower_id", sa.Integer(), nullable=False),
        sa.Column("tag", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("follower_id", "tag", name="tag_follows_pkey"),
        sa.ForeignKeyConstraint(["follower_id"], ["users.id"], name="tag_follows_follower_id_fkey", ondelete="CASCADE"),
    )


def downgrade() -> None:
    op.drop_table("tag_follows")
