from datetime import UTC, datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Text, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from conduit.models import Base
from conduit.models.article import Article
from conduit.models.user import User


def _now() -> datetime:
    return datetime.now(UTC)


class Comment(Base):
    __tablename__ = "comments"
    # Makale başına en çok bir seçili yorum olur.
    __table_args__ = (Index("uq_comments_picked", "article_id", unique=True, postgresql_where=text("picked")),)

    id: Mapped[int] = mapped_column(primary_key=True)
    body: Mapped[str] = mapped_column(Text)
    # Makale silinince yorumlarını veritabanı siler.
    article_id: Mapped[int] = mapped_column(ForeignKey("articles.id", ondelete="CASCADE"), index=True)
    author_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    # Cevaplanan yorum; makaleye yazılan yorumda boştur. Üst yorum silinince veritabanı boşaltır.
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("comments.id", ondelete="SET NULL"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    # Metnin son değiştiği an; hiç düzenlenmemiş yorumda boştur.
    edited_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Gizli yorumu yalnızca makalenin yazarı ve yorumun sahibi görür.
    hidden: Mapped[bool] = mapped_column(Boolean, default=False)
    # Makale yazarının öne çıkardığı yorum ("Yazarın seçimi").
    picked: Mapped[bool] = mapped_column(Boolean, default=False)

    article: Mapped[Article] = relationship()
    author: Mapped[User] = relationship()
