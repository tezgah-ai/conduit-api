"""follow_groups ve follow_group_members tabloları

Revision ID: 0054
Revises: 0053
"""
from alembic import op
import sqlalchemy as sa

revision = "0054"
down_revision = "0053"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "follow_groups",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("name_key", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name="follow_groups_pkey"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name="follow_groups_user_id_fkey", ondelete="CASCADE"),
        sa.UniqueConstraint("user_id", "name_key", name="uq_follow_groups_user_id_name_key"),
    )
    op.create_table(
        "follow_group_members",
        sa.Column("group_id", sa.Integer(), nullable=False),
        sa.Column("followed_id", sa.Integer(), nullable=False),
        sa.Column("follower_id", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("group_id", "followed_id", name="follow_group_members_pkey"),
        sa.ForeignKeyConstraint(
            ["group_id"], ["follow_groups.id"], name="follow_group_members_group_id_fkey", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["follower_id", "followed_id"],
            ["follows.follower_id", "follows.followed_id"],
            name="follow_group_members_follower_id_followed_id_fkey",
            ondelete="CASCADE",
        ),
    )
    op.create_index("ix_follow_group_members_follow", "follow_group_members", ["follower_id", "followed_id"])


def downgrade() -> None:
    op.drop_table("follow_group_members")
    op.drop_table("follow_groups")
