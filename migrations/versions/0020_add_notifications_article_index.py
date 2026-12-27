"""notifications: article bildirimi için partial unique index

Revision ID: 0020
Revises: 0019
"""
from alembic import op
import sqlalchemy as sa

revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Mevcut makaleler için bildirim oluşturulmaz.
    op.create_index(
        "uq_notifications_article",
        "notifications",
        ["recipient_id", "article_id"],
        unique=True,
        postgresql_where=sa.text("type = 'article'"),
    )


def downgrade() -> None:
    op.drop_index("uq_notifications_article", table_name="notifications")
