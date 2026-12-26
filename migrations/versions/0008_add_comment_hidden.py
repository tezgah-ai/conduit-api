"""comments.hidden kolonu

Revision ID: 0008
Revises: 0007
"""
from alembic import op
import sqlalchemy as sa

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Mevcut yorumlar açık kalır.
    op.add_column("comments", sa.Column("hidden", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    # Dikkat: kolon silinince gizli yorumlar herkese açılır.
    op.drop_column("comments", "hidden")
