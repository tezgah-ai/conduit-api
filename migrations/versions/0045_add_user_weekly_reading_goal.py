"""users: haftalık okuma hedefi

Revision ID: 0045
Revises: 0044
"""
from alembic import op
import sqlalchemy as sa

revision = "0045"
down_revision = "0044"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Mevcut hesapların hedefi yoktur.
    op.add_column("users", sa.Column("weekly_reading_goal", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("users", "weekly_reading_goal")
