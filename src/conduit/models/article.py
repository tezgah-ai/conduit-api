from datetime import UTC, datetime

from sqlalchemy import Boolean, DateTime,ForeignKey, Index, Text, false, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column, relationship

from conduit.models import Base
from conduit.models.user import User


def _now() -> datetime:
    return datetime.now(UTC)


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
