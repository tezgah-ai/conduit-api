"""users: bildirim türü tercihleri

Revision ID: 0030
Revises: 0029
"""
from alembic import op
import sqlalchemy as sa

revision = "0030"
down_revision = "0029"
branch_labels = None
depends_on = None

COLUMNS = ("notify_follow", "notify_comment", "notify_reply", "notify_mention", "notify_favorite", "notify_article")


def upgrade() -> None:
    # Mevcut hesaplarda bütün türler açıktır.
    for column in COLUMNS:
        op.add_column("users", sa.Column(column, sa.Boolean(), nullable=False, server_default=sa.true()))


def downgrade() -> None:
    for column in reversed(COLUMNS):
        op.drop_column("users", column)
