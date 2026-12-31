"""article_recommendation_sends tablosu: günlük öneri sınırının sayım kayıtları

Revision ID: 0049
Revises: 0048
"""
from alembic import op
import sqlalchemy as sa

revision = "0049"
down_revision = "0048"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "article_recommendation_sends",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("sender_id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name="article_recommendation_sends_pkey"),
        sa.ForeignKeyConstraint(
            ["sender_id"], ["users.id"], name="article_recommendation_sends_sender_id_fkey", ondelete="CASCADE"
        ),
    )
    op.create_index(
        "ix_article_recommendation_sends_sender_id_created_at",
        "article_recommendation_sends",
        ["sender_id", "created_at"],
    )
    # Son 24 saatin duran önerileri sınıra sayılmaya devam eder.
    op.execute(
        "INSERT INTO article_recommendation_sends (sender_id, created_at) "
        "SELECT sender_id, created_at FROM article_recommendations "
        "WHERE created_at > now() - interval '24 hours'"
    )


def downgrade() -> None:
    op.drop_table("article_recommendation_sends")
