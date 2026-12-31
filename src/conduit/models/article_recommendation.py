from datetime import UTC, datetime

from sqlalchemy import DateTime, ForeignKey, Index, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from conduit.models import Base


def _now() -> datetime:
    return datetime.now(UTC)


class ArticleRecommendation(Base):
    """`sender_id` kullanıcısı `article_id` makalesini `recipient_id` kullanıcısına önermiştir."""

    __tablename__ = "article_recommendations"
    __table_args__ = (
        UniqueConstraint(
            "sender_id", "recipient_id", "article_id", name="uq_article_recommendations_sender_recipient_article"
        ),
        Index("ix_article_recommendations_sender_id_created_at", "sender_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    # Gönderen, alıcı ya da makale silinince kaydı veritabanı siler.
    sender_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    recipient_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    article_id: Mapped[int] = mapped_column(ForeignKey("articles.id", ondelete="CASCADE"), index=True)
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class ArticleRecommendationSend(Base):
    """Günlük sınır için kabul edilmiş bir önerinin sayım kaydı.

    Alıcıya ve makaleye bağlı değildir: onlar silinse de kayıt kalır. Gönderen silinince veritabanı siler.
    """

    __tablename__ = "article_recommendation_sends"
    __table_args__ = (Index("ix_article_recommendation_sends_sender_id_created_at", "sender_id", "created_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    sender_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
