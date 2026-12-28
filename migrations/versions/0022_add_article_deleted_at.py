"""articles: silinme zamanı

Revision ID: 0022
Revises: 0021
"""
from alembic import op
import sqlalchemy as sa

revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Mevcut makaleler silinmemiştir.
    op.add_column("articles", sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index(
        "ix_articles_deleted_at", "articles", ["deleted_at"], postgresql_where=sa.text("deleted_at IS NOT NULL")
    )


def downgrade() -> None:
    # Eski sürüm silinme zamanını bilmez; silinmiş makaleler yeniden görünmesin diye kalıcı olarak silinir.
    op.execute("DELETE FROM articles WHERE deleted_at IS NOT NULL")
    op.drop_index("ix_articles_deleted_at", table_name="articles")
    op.drop_column("articles", "deleted_at")
