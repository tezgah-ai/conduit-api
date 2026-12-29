"""reading_lists ve reading_list_items tabloları

Revision ID: 0031
Revises: 0030
"""
from alembic import op
import sqlalchemy as sa

revision = "0031"
down_revision = "0030"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "reading_lists",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("name_key", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name="reading_lists_pkey"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name="reading_lists_user_id_fkey", ondelete="CASCADE"),
        sa.UniqueConstraint("user_id", "name_key", name="uq_reading_lists_user_id_name_key"),
    )
    op.create_table(
        "reading_list_items",
        sa.Column("list_id", sa.Integer(), nullable=False),
        sa.Column("article_id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("list_id", "article_id", name="reading_list_items_pkey"),
        sa.ForeignKeyConstraint(
            ["list_id"], ["reading_lists.id"], name="reading_list_items_list_id_fkey", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["article_id"], ["articles.id"], name="reading_list_items_article_id_fkey", ondelete="CASCADE"
        ),
    )
    op.create_index("ix_reading_list_items_article_id", "reading_list_items", ["article_id"])


def downgrade() -> None:
    op.drop_table("reading_list_items")
    op.drop_table("reading_lists")
