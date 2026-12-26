"""articles.draft kolonu; `drafts` slug'ı ayrılır

Revision ID: 0006
Revises: 0005
"""
import secrets

from alembic import op
import sqlalchemy as sa

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Mevcut makaleler yayımlanmış sayılır.
    op.add_column("articles", sa.Column("draft", sa.Boolean(), nullable=False, server_default=sa.false()))

    # `drafts` artık `GET /api/articles/drafts` adresidir; bu slug'daki makale yeni bir slug alır.
    articles = sa.table("articles", sa.column("slug", sa.Text()))
    while True:
        slug = f"drafts-{secrets.token_hex(4)}"
        if op.get_bind().execute(sa.select(articles.c.slug).where(articles.c.slug == slug)).first() is None:
            break
    op.execute(articles.update().where(articles.c.slug == "drafts").values(slug=slug))


def downgrade() -> None:
    # Dikkat: kolon silinince kalan taslaklar yayımlanmış olur. Eski slug geri verilmez.
    op.drop_column("articles", "draft")
