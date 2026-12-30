from datetime import UTC, datetime, timedelta

from sqlalchemy import Boolean, DateTime,ForeignKey, Index, Text, false, text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship, validates

from conduit.models import Base
from conduit.models.user import User

# Silinen makale bu süre boyunca saklanır, sonra kalıcı olarak silinir.
KEPT_FOR = timedelta(days=30)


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
    # Süresi dolan silinmiş makale de her okumada aranır; index yalnızca silinmiş makaleleri tutar.
    __table_args__ = (
        Index("ix_articles_publish_at", "publish_at", postgresql_where=text("publish_at IS NOT NULL")),
        Index("ix_articles_deleted_at", "deleted_at", postgresql_where=text("deleted_at IS NOT NULL")),
        # Seri, yazarın aynı anahtarlı makaleleridir.
        Index("ix_articles_author_id_series_key", "author_id", "series_key"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(Text, unique=True)
    title: Mapped[str] = mapped_column(Text)
    description: Mapped[str] = mapped_column(Text)
    body: Mapped[str] = mapped_column(Text)
    # Dizi, etiketlerin sırasını korur.
    tag_list: Mapped[list[str]] = mapped_column(ARRAY(Text))
    # Yazarın gönderdiği sırayla `{"name", "url"}` nesneleri.
    sources: Mapped[list[dict[str, str]]] = mapped_column(JSONB, default=list, server_default=text("'[]'::jsonb"))
    # Taslak yalnızca yazarına görünür.
    draft: Mapped[bool] = mapped_column(Boolean, default=False)
    # Zamanlanmış taslağın yayın zamanı; zamanlanmamış ve yayımlanmış makalede boştur.
    publish_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Okuyucuya yazıdan önce gösterilen içerik uyarısı; uyarısız makalede boştur.
    content_warning: Mapped[str | None] = mapped_column(Text)
    # Yorumlara kapalı makaleye yeni yorum eklenemez.
    comments_closed: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    author_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    # Seri adı ve karşılaştırma anahtarı (`services.series.series_key`); serisiz makalede ikisi de boştur.
    series: Mapped[str | None] = mapped_column(Text)
    series_key: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    # Silinme zamanı; silinmemiş makalede boştur. Silinmiş makale silinen yazılar dışında hiçbir yerde görünmez.
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    author: Mapped[User] = relationship()
    # Güncel `slug` dahil bütün `slug`'lar; makale silinince veritabanı siler.
    slugs: Mapped[list[ArticleSlug]] = relationship(cascade="all, delete-orphan", passive_deletes=True)

    @validates("slug")
    def _keep_slug(self, key: str, slug: str) -> str:
        """Atanan her `slug` kaydedilir; makalenin kendi eski `slug`'ı ikinci kez eklenmez."""
        if all(known.slug != slug for known in self.slugs):
            self.slugs.append(ArticleSlug(slug=slug))
        return slug
