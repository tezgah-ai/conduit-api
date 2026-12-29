from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from conduit.models import Base


class ArticleHighlight(Base):
    """`user_id` kullanıcısının `article_id` makalesinden sakladığı, yalnızca kendisinin gördüğü cümle.

    `occurrence`, `text`in gövdede kaçıncı geçişi olduğudur. `id` sırası saklanma sırasıdır.
    """

    __tablename__ = "article_highlights"
    # `text` uzun olabildiği için index'e girmez; tekrarı saklama isteği kullanıcı kilidi altında kontrol eder.
    __table_args__ = (Index("ix_article_highlights_user_id_article_id", "user_id", "article_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    # Kullanıcı ya da makale silinince cümleyi veritabanı siler.
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    article_id: Mapped[int] = mapped_column(ForeignKey("articles.id", ondelete="CASCADE"), index=True)
    text: Mapped[str] = mapped_column(Text)
    occurrence: Mapped[int]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
