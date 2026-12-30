"""article_recommendations tablosu, users.notify_recommendation ve bildirimin öneri bağlantısı

Revision ID: 0044
Revises: 0043
"""
from alembic import op
import sqlalchemy as sa

revision = "0044"
down_revision = "0043"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "article_recommendations",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("sender_id", sa.Integer(), nullable=False),
        sa.Column("recipient_id", sa.Integer(), nullable=False),
        sa.Column("article_id", sa.Integer(), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="article_recommendations_pkey"),
        sa.ForeignKeyConstraint(
            ["sender_id"], ["users.id"], name="article_recommendations_sender_id_fkey", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["recipient_id"], ["users.id"], name="article_recommendations_recipient_id_fkey", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["article_id"], ["articles.id"], name="article_recommendations_article_id_fkey", ondelete="CASCADE"
        ),
        sa.UniqueConstraint(
            "sender_id", "recipient_id", "article_id", name="uq_article_recommendations_sender_recipient_article"
        ),
    )
    op.create_index(
        "ix_article_recommendations_sender_id_created_at", "article_recommendations", ["sender_id", "created_at"]
    )
    op.create_index("ix_article_recommendations_recipient_id", "article_recommendations", ["recipient_id"])
    op.create_index("ix_article_recommendations_article_id", "article_recommendations", ["article_id"])
    # Mevcut hesaplarda tür açıktır.
    op.add_column("users", sa.Column("notify_recommendation", sa.Boolean(), nullable=False, server_default=sa.true()))
    op.add_column("notifications", sa.Column("recommendation_id", sa.Integer(), nullable=True))
    op.create_foreign_key(
        "notifications_recommendation_id_fkey",
        "notifications",
        "article_recommendations",
        ["recommendation_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_index("ix_notifications_recommendation_id", "notifications", ["recommendation_id"])


def downgrade() -> None:
    op.execute("DELETE FROM notifications WHERE type = 'recommendation'")
    op.drop_index("ix_notifications_recommendation_id", table_name="notifications")
    op.drop_constraint("notifications_recommendation_id_fkey", "notifications", type_="foreignkey")
    op.drop_column("notifications", "recommendation_id")
    op.drop_column("users", "notify_recommendation")
    op.drop_table("article_recommendations")
