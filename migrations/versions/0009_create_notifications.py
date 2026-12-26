"""notifications tablosu

Revision ID: 0009
Revises: 0008
"""
from alembic import op
import sqlalchemy as sa

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Tablo boş başlar: mevcut takip, favori ve yorumlar için bildirim oluşturulmaz.
    op.create_table(
        "notifications",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("recipient_id", sa.Integer(), nullable=False),
        sa.Column("actor_id", sa.Integer(), nullable=False),
        sa.Column("type", sa.Text(), nullable=False),
        sa.Column("article_id", sa.Integer(), nullable=True),
        sa.Column("comment_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("read", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="notifications_pkey"),
        sa.ForeignKeyConstraint(["recipient_id"], ["users.id"], name="notifications_recipient_id_fkey"),
        sa.ForeignKeyConstraint(["actor_id"], ["users.id"], name="notifications_actor_id_fkey"),
        sa.ForeignKeyConstraint(
            ["article_id"], ["articles.id"], name="notifications_article_id_fkey", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["comment_id"], ["comments.id"], name="notifications_comment_id_fkey", ondelete="CASCADE"
        ),
    )
    op.create_index("ix_notifications_recipient_id", "notifications", ["recipient_id"])
    op.create_index("ix_notifications_article_id", "notifications", ["article_id"])
    op.create_index("ix_notifications_comment_id", "notifications", ["comment_id"])
    op.create_index(
        "uq_notifications_follow",
        "notifications",
        ["recipient_id", "actor_id"],
        unique=True,
        postgresql_where=sa.text("type = 'follow'"),
    )
    op.create_index(
        "uq_notifications_favorite",
        "notifications",
        ["actor_id", "article_id"],
        unique=True,
        postgresql_where=sa.text("type = 'favorite'"),
    )


def downgrade() -> None:
    op.drop_table("notifications")
