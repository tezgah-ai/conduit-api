from datetime import UTC, datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Text, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from conduit.models import Base
from conduit.models.announcement import Announcement
from conduit.models.article import Article
from conduit.models.article_recommendation import ArticleRecommendation
from conduit.models.typo_suggestion import TypoSuggestion
from conduit.models.user import User


def _now() -> datetime:
    return datetime.now(UTC)


class Notification(Base):
    """`actor_id` kullanıcısının eylemi `recipient_id` kullanıcısına bildirilir."""

    __tablename__ = "notifications"
    # Aynı takip, aynı favori ve aynı alıcının aynı makale ya da arama bildirimi için tek kayıt olur;
    # her yorumun kendi kayıtları vardır.
    __table_args__ = (
        Index(
            "uq_notifications_follow",
            "recipient_id",
            "actor_id",
            unique=True,
            postgresql_where=text("type = 'follow'"),
        ),
        Index(
            "uq_notifications_favorite",
            "actor_id",
            "article_id",
            unique=True,
            postgresql_where=text("type = 'favorite'"),
        ),
        Index(
            "uq_notifications_article",
            "recipient_id",
            "article_id",
            unique=True,
            postgresql_where=text("type = 'article'"),
        ),
        Index(
            "uq_notifications_search",
            "recipient_id",
            "article_id",
            unique=True,
            postgresql_where=text("type = 'search'"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    recipient_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    actor_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    # `follow`, `favorite`, `comment`, `reply`, `mention`, `article`, `suggestion`, `suggestion_fixed`,
    # `suggestion_declined`, `announcement`, `recommendation`, `goal`, `pick`, `search`, `question` ya da `answer`.
    type: Mapped[str] = mapped_column(Text)
    # Takipte boştur. Makale ya da yorum silinince bildirimi veritabanı siler.
    article_id: Mapped[int | None] = mapped_column(ForeignKey("articles.id", ondelete="CASCADE"), index=True)
    comment_id: Mapped[int | None] = mapped_column(ForeignKey("comments.id", ondelete="CASCADE"), index=True)
    # Yalnızca öneri türlerinde doludur. Öneri silinince bildirimi veritabanı siler.
    suggestion_id: Mapped[int | None] = mapped_column(
        ForeignKey("typo_suggestions.id", ondelete="CASCADE"), index=True
    )
    # Yalnızca `announcement` türünde doludur. Duyurunun kaydı silinince bildirimi veritabanı siler.
    announcement_id: Mapped[int | None] = mapped_column(
        ForeignKey("announcements.id", ondelete="CASCADE"), index=True
    )
    # Yalnızca `recommendation` türünde doludur. Öneri silinince bildirimi veritabanı siler.
    recommendation_id: Mapped[int | None] = mapped_column(
        ForeignKey("article_recommendations.id", ondelete="CASCADE"), index=True
    )
    # Yalnızca `question` ve `answer` türlerinde doludur. Soru silinince bildirimi veritabanı siler.
    question_id: Mapped[int | None] = mapped_column(ForeignKey("questions.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    read: Mapped[bool] = mapped_column(Boolean, default=False)

    actor: Mapped[User] = relationship(foreign_keys=[actor_id])
    article: Mapped[Article | None] = relationship()
    suggestion: Mapped[TypoSuggestion | None] = relationship()
    announcement: Mapped[Announcement | None] = relationship()
    recommendation: Mapped[ArticleRecommendation | None] = relationship()
