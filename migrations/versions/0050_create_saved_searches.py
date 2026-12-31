"""saved_searches tablosu: kullanıcının kayıtlı aramaları

Revision ID: 0050
Revises: 0049
"""
from alembic import op
import sqlalchemy as sa

revision = "0050"
down_revision = "0049"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "saved_searches",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("name_key", sa.Text(), nullable=False),
        sa.Column("q", sa.Text(), nullable=False),
        sa.Column("period", sa.Text(), nullable=True),
        sa.Column("sort", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("id", name="saved_searches_pkey"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name="saved_searches_user_id_fkey", ondelete="CASCADE"),
        sa.UniqueConstraint("user_id", "name_key", name="uq_saved_searches_user_id_name_key"),
    )


def downgrade() -> None:
    op.drop_table("saved_searches")
