"""users: makale kapaklarını gizleme tercihi

Revision ID: 0023
Revises: 0022
"""
from alembic import op
import sqlalchemy as sa

revision = "0023"
down_revision = "0022"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Mevcut hesaplar kapakları görmeye devam eder.
    op.add_column("users", sa.Column("hide_covers", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    op.drop_column("users", "hide_covers")
