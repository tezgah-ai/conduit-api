from datetime import date

from sqlalchemy import Index, Text, false, func, text, true
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from conduit.models import Base

# Açılıp kapatılabilen bildirim türleri; her birinin `notify_<tür>` sütunu vardır.
NOTIFICATION_TYPES = ("follow", "comment", "reply", "mention", "favorite", "article", "announcement", "recommendation", "goal")


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(Text, unique=True)
    email: Mapped[str] = mapped_column(Text, unique=True)
    password_hash: Mapped[str] = mapped_column(Text)
    bio: Mapped[str | None] = mapped_column(Text)
    image: Mapped[str | None] = mapped_column(Text)
    # Profil adresleri, gösterilme sırasıyla `{name, url}` öğeleri. Liste her güncellemede bütün olarak yazılır.
    links: Mapped[list[dict[str, str]]] = mapped_column(JSONB, default=list, server_default=text("'[]'::jsonb"))
    hide_covers: Mapped[bool] = mapped_column(default=False, server_default=false())
    keep_reading_history: Mapped[bool] = mapped_column(default=True, server_default=true())
    accepts_questions: Mapped[bool] = mapped_column(default=True, server_default=true())
    # Haftada okunmak istenen yazı sayısı; hedef yoksa boştur.
    weekly_reading_goal: Mapped[int | None]
    notify_follow: Mapped[bool] = mapped_column(default=True, server_default=true())
    notify_comment: Mapped[bool] = mapped_column(default=True, server_default=true())
    notify_reply: Mapped[bool] = mapped_column(default=True, server_default=true())
    notify_mention: Mapped[bool] = mapped_column(default=True, server_default=true())
    notify_favorite: Mapped[bool] = mapped_column(default=True, server_default=true())
    notify_article: Mapped[bool] = mapped_column(default=True, server_default=true())
    notify_announcement: Mapped[bool] = mapped_column(default=True, server_default=true())
    notify_recommendation: Mapped[bool] = mapped_column(default=True, server_default=true())
    notify_goal: Mapped[bool] = mapped_column(default=True, server_default=true())
    # Son `goal` bildiriminin haftasının Pazartesi günü; hiç bildirim oluşmadıysa boştur.
    goal_notified_week: Mapped[date | None]

    @property
    def notification_preferences(self) -> dict[str, bool]:
        return {kind: getattr(self, f"notify_{kind}") for kind in NOTIFICATION_TYPES}


# Teklik harf büyüklüğüne bakmaz.
Index("uq_users_username_lower", func.lower(User.username), unique=True)
Index("uq_users_email_lower", func.lower(User.email), unique=True)
