"""articles: seri adı ve karşılaştırma anahtarı

Revision ID: 0025
Revises: 0024
"""
from alembic import op
import sqlalchemy as sa

revision = "0025"
down_revision = "0024"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Mevcut makaleler serisizdir.
    op.add_column("articles", sa.Column("series", sa.Text(), nullable=True))
    op.add_column("articles", sa.Column("series_key", sa.Text(), nullable=True))
    op.create_index("ix_articles_author_id_series_key", "articles", ["author_id", "series_key"])


def downgrade() -> None:
    op.drop_index("ix_articles_author_id_series_key", table_name="articles")
    op.drop_column("articles", "series_key")
    op.drop_column("articles", "series")
