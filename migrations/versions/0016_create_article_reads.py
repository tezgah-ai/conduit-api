"""article_reads tablosu

Revision ID: 0016
Revises: 0015
"""
from alembic import op
import sqlalchemy as sa

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "article_reads",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("article_id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=True),
        sa.Column("reader_id", sa.String(length=64), nullable=True),
        sa.PrimaryKeyConstraint("id", name="article_reads_pkey"),
        sa.ForeignKeyConstraint(
            ["article_id"], ["articles.id"], name="article_reads_article_id_fkey", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name="article_reads_user_id_fkey", ondelete="CASCADE"),
        sa.UniqueConstraint("article_id", "user_id", name="article_reads_article_id_user_id_key"),
        sa.UniqueConstraint("article_id", "reader_id", name="article_reads_article_id_reader_id_key"),
        sa.CheckConstraint("num_nonnulls(user_id, reader_id) = 1", name="article_reads_one_reader_check"),
    )
    op.create_index("ix_article_reads_user_id", "article_reads", ["user_id"])


def downgrade() -> None:
    op.drop_table("article_reads")
