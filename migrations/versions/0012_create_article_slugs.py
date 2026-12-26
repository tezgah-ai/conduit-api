"""article_slugs tablosu

Revision ID: 0012
Revises: 0011
"""
from alembic import op
import sqlalchemy as sa

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "article_slugs",
        sa.Column("slug", sa.Text(), nullable=False),
        sa.Column("article_id", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("slug", name="article_slugs_pkey"),
        sa.ForeignKeyConstraint(
            ["article_id"], ["articles.id"], name="article_slugs_article_id_fkey", ondelete="CASCADE"
        ),
    )
    op.create_index("ix_article_slugs_article_id", "article_slugs", ["article_id"])
    # Mevcut makalelerin güncel `slug`'ları taşınır; daha önce değişmiş başlıkların `slug`'ı yenilenmez.
    op.execute("INSERT INTO article_slugs (slug, article_id) SELECT slug, id FROM articles")


def downgrade() -> None:
    op.drop_table("article_slugs")
