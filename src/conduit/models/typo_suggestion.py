from datetime import UTC, datetime

from sqlalchemy import DateTime, ForeignKey, Index, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from conduit.models import Base
from conduit.models.user import User

# Yazarın verebileceği cevaplar; cevaplanmamış öneri `pending` durumundadır.
ANSWERS = ("fixed", "declined")


def _now() -> datetime:
    return datetime.now(UTC)


class TypoSuggestion(Base):
    """`sender_id` kullanıcısı `article_id` makalesinde `original` yerine `correction` yazılmasını önermiştir."""

    __tablename__ = "typo_suggestions"

    id: Mapped[int] = mapped_column(primary_key=True)
    # Makale ya da gönderen silinince öneriyi veritabanı siler.
    article_id: Mapped[int] = mapped_column(ForeignKey("articles.id", ondelete="CASCADE"), index=True)
    sender_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    original: Mapped[str] = mapped_column(Text)
    correction: Mapped[str] = mapped_column(Text)
    # `pending`, `fixed` ya da `declined`.
    status: Mapped[str] = mapped_column(Text, default="pending")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    sender: Mapped[User] = relationship()


# Aynı gönderen, makale ve iki metin için tek kayıt olur. Uzun metinler index satırı sınırını aştığı için
# index metinlerin özetini tutar.
Index(
    "uq_typo_suggestions_sender_article_texts",
    TypoSuggestion.sender_id,
    TypoSuggestion.article_id,
    func.md5(TypoSuggestion.original),
    func.md5(TypoSuggestion.correction),
    unique=True,
)
