"""list_share_links tablosu

Revision ID: 0034
Revises: 0033
"""
from alembic import op
import sqlalchemy as sa

revision = "0034"
down_revision = "0033"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "list_share_links",
        sa.Column("list_id", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("token", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("list_id", name="list_share_links_pkey"),
        sa.ForeignKeyConstraint(
            ["list_id"], ["reading_lists.id"], name="list_share_links_list_id_fkey", ondelete="CASCADE"
        ),
        sa.UniqueConstraint("token", name="list_share_links_token_key"),
    )


def downgrade() -> None:
    op.drop_table("list_share_links")
