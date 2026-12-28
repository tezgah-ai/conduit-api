from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from conduit.models import Base


class ArticleVersion(Base):
    """Makalenin bir güncellemeden önceki başlığı, açıklaması, metni ve etiketleri."""

    __tablename__ = "article_versions"

    # `id` sırası saklanma sırasıdır: sürümler makale satırı kilitliyken eklenir.
    id: Mapped[int] = mapped_column(primary_key=True)
    article_id: Mapped[int] = mapped_column(ForeignKey("articles.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(Text)
    description: Mapped[str] = mapped_column(Text)
    body: Mapped[str] = mapped_column(Text)
    tag_list: Mapped[list[str]] = mapped_column(ARRAY(Text))
    # Bu hâlin kaydedildiği zaman: güncellemeden önceki `updated_at`.
    saved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
