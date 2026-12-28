"""share_links tablosu

Revision ID: 0027
Revises: 0026
"""
from alembic import op
import sqlalchemy as sa

revision = "0027"
down_revision = "0026"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "share_links",
        sa.Column("article_id", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("token", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("article_id", name="share_links_pkey"),
        sa.UniqueConstraint("token", name="share_links_token_key"),
        sa.ForeignKeyConstraint(
            ["article_id"], ["articles.id"], name="share_links_article_id_fkey", ondelete="CASCADE"
        ),
    )


def downgrade() -> None:
    op.drop_table("share_links")
