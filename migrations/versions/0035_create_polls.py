"""polls, poll_options ve poll_votes tabloları

Revision ID: 0035
Revises: 0034
"""
from alembic import op
import sqlalchemy as sa

revision = "0035"
down_revision = "0034"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "polls",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("article_id", sa.Integer(), nullable=False),
        sa.Column("question", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="polls_pkey"),
        sa.ForeignKeyConstraint(["article_id"], ["articles.id"], name="polls_article_id_fkey", ondelete="CASCADE"),
        sa.UniqueConstraint("article_id", name="polls_article_id_key"),
    )
    op.create_table(
        "poll_options",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("poll_id", sa.Integer(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="poll_options_pkey"),
        sa.ForeignKeyConstraint(["poll_id"], ["polls.id"], name="poll_options_poll_id_fkey", ondelete="CASCADE"),
    )
    op.create_index("ix_poll_options_poll_id", "poll_options", ["poll_id"])
    op.create_table(
        "poll_votes",
        sa.Column("poll_id", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("user_id", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("option_id", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("poll_id", "user_id", name="poll_votes_pkey"),
        sa.ForeignKeyConstraint(["poll_id"], ["polls.id"], name="poll_votes_poll_id_fkey", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name="poll_votes_user_id_fkey", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["option_id"], ["poll_options.id"], name="poll_votes_option_id_fkey", ondelete="CASCADE"
        ),
    )
    op.create_index("ix_poll_votes_user_id", "poll_votes", ["user_id"])
    op.create_index("ix_poll_votes_option_id", "poll_votes", ["option_id"])


def downgrade() -> None:
    op.drop_table("poll_votes")
    op.drop_table("poll_options")
    op.drop_table("polls")
