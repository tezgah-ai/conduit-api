"""author_mutes tablosu: sessize alınan yazarlar

Revision ID: 0051
Revises: 0050
"""
from alembic import op
import sqlalchemy as sa

revision = "0051"
down_revision = "0050"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "author_mutes",
        sa.Column("muter_id", sa.Integer(), nullable=False),
        sa.Column("muted_id", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("muter_id", "muted_id", name="author_mutes_pkey"),
        sa.ForeignKeyConstraint(["muter_id"], ["users.id"], name="author_mutes_muter_id_fkey", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["muted_id"], ["users.id"], name="author_mutes_muted_id_fkey", ondelete="CASCADE"),
    )
    op.create_index("ix_author_mutes_muted_id", "author_mutes", ["muted_id"])


def downgrade() -> None:
    op.drop_table("author_mutes")
