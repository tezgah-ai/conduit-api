"""blocks tablosu

Revision ID: 0018
Revises: 0017
"""
from alembic import op
import sqlalchemy as sa

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "blocks",
        sa.Column("blocker_id", sa.Integer(), nullable=False),
        sa.Column("blocked_id", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("blocker_id", "blocked_id", name="blocks_pkey"),
        sa.ForeignKeyConstraint(["blocker_id"], ["users.id"], name="blocks_blocker_id_fkey", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["blocked_id"], ["users.id"], name="blocks_blocked_id_fkey", ondelete="CASCADE"),
    )
    op.create_index("ix_blocks_blocked_id", "blocks", ["blocked_id"])


def downgrade() -> None:
    op.drop_table("blocks")
