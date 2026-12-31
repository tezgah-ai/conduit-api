"""comments.picked kolonu: makale başına en çok bir seçili yorum

Revision ID: 0050
Revises: 0049
"""
from alembic import op
import sqlalchemy as sa

revision = "0050"
down_revision = "0049"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Mevcut yorumlar seçili değildir.
    op.add_column("comments", sa.Column("picked", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.create_index("uq_comments_picked", "comments", ["article_id"], unique=True, postgresql_where=sa.text("picked"))


def downgrade() -> None:
    op.drop_index("uq_comments_picked", table_name="comments")
    op.drop_column("comments", "picked")
