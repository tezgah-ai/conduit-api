from sqlalchemy import ForeignKey, Text, UniqueConstraint, false
from sqlalchemy.orm import Mapped, mapped_column

from conduit.models import Base


class SavedSearch(Base):
    """`user_id` kullanıcısının adlandırıp kaydettiği arama; `id` sırası kayıt sırasıdır."""

    __tablename__ = "saved_searches"
    # Kullanıcının aramaları da bu index ile aranır (`user_id` ile başlar).
    __table_args__ = (UniqueConstraint("user_id", "name_key", name="uq_saved_searches_user_id_name_key"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(Text)
    # Adın karşılaştırma anahtarı (`services.reading_lists.name_key`).
    name_key: Mapped[str] = mapped_column(Text)
    q: Mapped[str] = mapped_column(Text)
    period: Mapped[str | None] = mapped_column(Text)
    sort: Mapped[str | None] = mapped_column(Text)
    # Aramaya uyan yeni yazı sahibine bildirilsin mi?
    notify: Mapped[bool] = mapped_column(default=False, server_default=false())
