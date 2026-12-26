"""articles.comments_closed kolonu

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
    # Mevcut makaleler yorumlara açık kalır.
    op.add_column("articles", sa.Column("comments_closed", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    # Dikkat: kolon silinince kapalı makaleler yeniden yorum alır.
    op.drop_column("articles", "comments_closed")
