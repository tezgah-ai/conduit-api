"""users: hedef bildirimi tercihi ve son bildirimin haftası

Revision ID: 0048
Revises: 0047
"""
from alembic import op
import sqlalchemy as sa

revision = "0048"
down_revision = "0047"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Mevcut hesaplarda tür açıktır; geriye dönük bildirim yoktur.
    op.add_column("users", sa.Column("notify_goal", sa.Boolean(), server_default=sa.true(), nullable=False))
    op.add_column("users", sa.Column("goal_notified_week", sa.Date(), nullable=True))


def downgrade() -> None:
    op.drop_column("users", "goal_notified_week")
    op.drop_column("users", "notify_goal")
