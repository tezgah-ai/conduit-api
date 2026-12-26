"""articles.publish_at kolonu

Revision ID: 0007
Revises: 0006
"""
from alembic import op
import sqlalchemy as sa

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("articles", sa.Column("publish_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index(
        "ix_articles_publish_at", "articles", ["publish_at"], postgresql_where=sa.text("publish_at IS NOT NULL")
    )


def downgrade() -> None:
    # Zamanlanmış makaleler taslak kalır; yayın zamanları silinir. Index kolonla birlikte silinir.
    op.drop_column("articles", "publish_at")
