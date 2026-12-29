"""typo_suggestions tablosu ve notifications.suggestion_id sütunu

Revision ID: 0036
Revises: 0035
"""
from alembic import op
import sqlalchemy as sa

revision = "0036"
down_revision = "0035"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "typo_suggestions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("article_id", sa.Integer(), nullable=False),
        sa.Column("sender_id", sa.Integer(), nullable=False),
        sa.Column("original", sa.Text(), nullable=False),
        sa.Column("correction", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name="typo_suggestions_pkey"),
        sa.ForeignKeyConstraint(
            ["article_id"], ["articles.id"], name="typo_suggestions_article_id_fkey", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["sender_id"], ["users.id"], name="typo_suggestions_sender_id_fkey", ondelete="CASCADE"
        ),
    )
    op.create_index("ix_typo_suggestions_article_id", "typo_suggestions", ["article_id"])
    op.create_index(
        "uq_typo_suggestions_sender_article_texts",
        "typo_suggestions",
        ["sender_id", "article_id", sa.text("md5(original)"), sa.text("md5(correction)")],
        unique=True,
    )
    op.add_column("notifications", sa.Column("suggestion_id", sa.Integer(), nullable=True))
    op.create_foreign_key(
        "notifications_suggestion_id_fkey",
        "notifications",
        "typo_suggestions",
        ["suggestion_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_index("ix_notifications_suggestion_id", "notifications", ["suggestion_id"])


def downgrade() -> None:
    op.drop_index("ix_notifications_suggestion_id", "notifications")
    op.drop_constraint("notifications_suggestion_id_fkey", "notifications", type_="foreignkey")
    op.drop_column("notifications", "suggestion_id")
    op.drop_table("typo_suggestions")
