"""announcements tablosu, users.notify_announcement ve bildirimin duyuru bağlantısı

Revision ID: 0041
Revises: 0040
"""
from alembic import op
import sqlalchemy as sa

revision = "0041"
down_revision = "0040"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "announcements",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("author_id", sa.Integer(), nullable=False),
        sa.Column("body", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="announcements_pkey"),
        sa.ForeignKeyConstraint(["author_id"], ["users.id"], name="announcements_author_id_fkey", ondelete="CASCADE"),
    )
    op.create_index("ix_announcements_author_id_created_at", "announcements", ["author_id", "created_at"])
    # Mevcut hesaplarda tür açıktır.
    op.add_column("users", sa.Column("notify_announcement", sa.Boolean(), nullable=False, server_default=sa.true()))
    op.add_column("notifications", sa.Column("announcement_id", sa.Integer(), nullable=True))
    op.create_foreign_key(
        "notifications_announcement_id_fkey",
        "notifications",
        "announcements",
        ["announcement_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_index("ix_notifications_announcement_id", "notifications", ["announcement_id"])


def downgrade() -> None:
    op.execute("DELETE FROM notifications WHERE type = 'announcement'")
    op.drop_index("ix_notifications_announcement_id", table_name="notifications")
    op.drop_constraint("notifications_announcement_id_fkey", "notifications", type_="foreignkey")
    op.drop_column("notifications", "announcement_id")
    op.drop_column("users", "notify_announcement")
    op.drop_table("announcements")
