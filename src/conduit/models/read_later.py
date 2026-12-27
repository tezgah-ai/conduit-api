from datetime import UTC, datetime

from sqlalchemy import DateTime, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column

from conduit.models import Base


def _now() -> datetime:
    return datetime.now(UTC)


class ReadLater(Base):
    """`user_id` kullanıcısı `article_id` makalesini okuma listesine eklemiştir."""

    __tablename__ = "read_later"

    # Birleşik primary key çifti tekil tutar. Kullanıcı ya da makale silinince kaydı veritabanı siler.
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    # Makale silme `article_id` ile arar; primary key index'i `user_id` ile başladığı için ayrı index gerekir.
    article_id: Mapped[int] = mapped_column(
        ForeignKey("articles.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    # İlk kaydedilme zamanı; okuma listesinin sırası budur.
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
