"""questions tablosu, users.accepts_questions sütunu ve bildirimin soru bağlantısı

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
    # Mevcut kullanıcılar da soru alır.
    op.add_column("users", sa.Column("accepts_questions", sa.Boolean(), server_default=sa.true(), nullable=False))
    op.create_table(
        "questions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("asker_id", sa.Integer(), nullable=False),
        sa.Column("author_id", sa.Integer(), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("answer", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("answered_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name="questions_pkey"),
        sa.ForeignKeyConstraint(["asker_id"], ["users.id"], name="questions_asker_id_fkey", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["author_id"], ["users.id"], name="questions_author_id_fkey", ondelete="CASCADE"),
    )
    op.create_index("ix_questions_asker_id", "questions", ["asker_id"])
    op.create_index("ix_questions_author_id", "questions", ["author_id"])
    op.create_index(
        "uq_questions_pending",
        "questions",
        ["asker_id", "author_id"],
        unique=True,
        postgresql_where=sa.text("answered_at IS NULL"),
    )
    op.add_column("notifications", sa.Column("question_id", sa.Integer(), nullable=True))
    op.create_foreign_key(
        "notifications_question_id_fkey",
        "notifications",
        "questions",
        ["question_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_index("ix_notifications_question_id", "notifications", ["question_id"])


def downgrade() -> None:
    # Soru bildirimleri soru olmadan gösterilemez.
    op.execute("DELETE FROM notifications WHERE type IN ('question', 'answer')")
    op.drop_column("notifications", "question_id")
    op.drop_table("questions")
    op.drop_column("users", "accepts_questions")
