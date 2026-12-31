"""saved_searches.notify sütunu ve `search` bildiriminin tekillik index'i

Revision ID: 0053
Revises: 0052
"""
from alembic import op
import sqlalchemy as sa

revision = "0053"
down_revision = "0052"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Mevcut aramalar da `false` olur.
    op.add_column("saved_searches", sa.Column("notify", sa.Boolean(), server_default=sa.false(), nullable=False))
    op.create_index(
        "uq_notifications_search",
        "notifications",
        ["recipient_id", "article_id"],
        unique=True,
        postgresql_where=sa.text("type = 'search'"),
    )


def downgrade() -> None:
    op.drop_index("uq_notifications_search", table_name="notifications")
    op.drop_column("saved_searches", "notify")
