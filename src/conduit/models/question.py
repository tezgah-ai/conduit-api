from datetime import UTC, datetime

from sqlalchemy import DateTime, ForeignKey, Index, Text, func, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from conduit.models import Base
from conduit.models.user import User


def _now() -> datetime:
    return datetime.now(UTC)


class Question(Base):
    """`asker_id` kullanıcısının `author_id` yazarına sorusu; cevaplanana kadar `answer` ve `answered_at` boştur."""

    __tablename__ = "questions"
    # Soranın aynı yazarda en fazla bir cevaplanmamış sorusu olur. İki hesaptan biri silinince soruyu veritabanı siler.
    __table_args__ = (
        Index(
            "uq_questions_pending",
            "asker_id",
            "author_id",
            unique=True,
            postgresql_where=text("answered_at IS NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    asker_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    author_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    body: Mapped[str] = mapped_column(Text)
    answer: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, server_default=func.now())
    answered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    asker: Mapped[User] = relationship(foreign_keys=[asker_id])
