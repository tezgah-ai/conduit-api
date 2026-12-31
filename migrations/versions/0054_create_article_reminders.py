"""article_reminders tablosu

Revision ID: 0054
Revises: 0053
"""
from alembic import op
import sqlalchemy as sa

revision = "0054"
down_revision = "0053"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "article_reminders",
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("article_id", sa.Integer(), nullable=False),
        sa.Column("remind_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("user_id", "article_id", name="article_reminders_pkey"),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name="article_reminders_user_id_fkey", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["article_id"], ["articles.id"], name="article_reminders_article_id_fkey", ondelete="CASCADE"
        ),
    )
    op.create_index("ix_article_reminders_article_id", "article_reminders", ["article_id"])
    op.create_index("ix_article_reminders_remind_at", "article_reminders", ["remind_at"])


def downgrade() -> None:
    op.drop_table("article_reminders")
