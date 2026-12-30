"""reading_history tablosu ve users.keep_reading_history

Revision ID: 0042
Revises: 0041
"""
from alembic import op
import sqlalchemy as sa

revision = "0042"
down_revision = "0041"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Eski okumalar aktarılmaz: okunma zamanları yoktur.
    op.create_table(
        "reading_history",
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("article_id", sa.Integer(), nullable=False),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("user_id", "article_id", name="reading_history_pkey"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name="reading_history_user_id_fkey", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["article_id"], ["articles.id"], name="reading_history_article_id_fkey", ondelete="CASCADE"
        ),
    )
    op.create_index("ix_reading_history_article_id", "reading_history", ["article_id"])
    # Mevcut hesaplarda geçmiş açıktır.
    op.add_column("users", sa.Column("keep_reading_history", sa.Boolean(), nullable=False, server_default=sa.true()))


def downgrade() -> None:
    op.drop_column("users", "keep_reading_history")
    op.drop_table("reading_history")
