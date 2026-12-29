from datetime import UTC, datetime

from sqlalchemy import DateTime, ForeignKey, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from conduit.models import Base


def _now() -> datetime:
    return datetime.now(UTC)


class ReadingList(Base):
    """`user_id` kullanıcısının adlandırılmış okuma listesi."""

    __tablename__ = "reading_lists"
    # Kullanıcının listeleri de bu index ile aranır (`user_id` ile başlar).
    __table_args__ = (UniqueConstraint("user_id", "name_key", name="uq_reading_lists_user_id_name_key"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(Text)
    # Adın karşılaştırma anahtarı (`services.reading_lists.name_key`).
    name_key: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class ReadingListItem(Base):
    """`article_id` makalesi `list_id` listesindedir."""

    __tablename__ = "reading_list_items"

    # Birleşik primary key çifti tekil tutar. Liste ya da makale silinince kaydı veritabanı siler.
    list_id: Mapped[int] = mapped_column(ForeignKey("reading_lists.id", ondelete="CASCADE"), primary_key=True)
    # Makale silme `article_id` ile arar; primary key index'i `list_id` ile başladığı için ayrı index gerekir.
    article_id: Mapped[int] = mapped_column(
        ForeignKey("articles.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    # İlk eklenme zamanı; listedeki yazıların sırası budur.
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
