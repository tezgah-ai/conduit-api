"""tag_mutes tablosu

Revision ID: 0032
Revises: 0031
"""
from alembic import op
import sqlalchemy as sa

revision = "0032"
down_revision = "0031"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "tag_mutes",
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("tag", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("user_id", "tag", name="tag_mutes_pkey"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name="tag_mutes_user_id_fkey", ondelete="CASCADE"),
    )


def downgrade() -> None:
    op.drop_table("tag_mutes")
