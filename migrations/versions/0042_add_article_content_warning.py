"""articles.content_warning alanı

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
    # Var olan makaleler uyarısız kalır.
    op.add_column("articles", sa.Column("content_warning", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("articles", "content_warning")
