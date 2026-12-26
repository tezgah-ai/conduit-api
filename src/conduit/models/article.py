from datetime import UTC, datetime

from sqlalchemy import Boolean, DateTime,ForeignKey, Index, Text, false, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column, relationship, validates

from conduit.models import Base
from conduit.models.user import User


def _now() -> datetime:
    return datetime.now(UTC)


class ArticleSlug(Base):
    """Makalenin güncel ya da eski `slug`'ı; bir `slug` yalnızca bir makaleye aittir."""

    __tablename__ = "article_slugs"

    slug: Mapped[str] = mapped_column(Text, primary_key=True)
    article_id: Mapped[int] = mapped_column(ForeignKey("articles.id", ondelete="CASCADE"), index=True)


class Article(Base):
    __tablename__ = "articles"
    # Her okumada zamanı gelen makale aranır; index yalnızca zamanlanmış makaleleri tutar.
    __table_args__ = (Index("ix_articles_publish_at", "publish_at", postgresql_where=text("publish_at IS NOT NULL")),)

    id: Mapped[int] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(Text, unique=True)
    title: Mapped[str] = mapped_column(Text)
    description: Mapped[str] = mapped_column(Text)
    body: Mapped[str] = mapped_column(Text)
    # Dizi, etiketlerin sırasını korur.
    tag_list: Mapped[list[str]] = mapped_column(ARRAY(Text))
    # Taslak yalnızca yazarına görünür.
    draft: Mapped[bool] = mapped_column(Boolean, default=False)
    # Zamanlanmış taslağın yayın zamanı; zamanlanmamış ve yayımlanmış makalede boştur.
    publish_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Yorumlara kapalı makaleye yeni yorum eklenemez.
    comments_closed: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    author_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    author: Mapped[User] = relationship()
    # Güncel `slug` dahil bütün `slug`'lar; makale silinince veritabanı siler.
    slugs: Mapped[list[ArticleSlug]] = relationship(cascade="all, delete-orphan", passive_deletes=True)

    @validates("slug")
    def _keep_slug(self, key: str, slug: str) -> str:
        """Atanan her `slug` kaydedilir; makalenin kendi eski `slug`'ı ikinci kez eklenmez."""
        if all(known.slug != slug for known in self.slugs):
            self.slugs.append(ArticleSlug(slug=slug))
        return slug
