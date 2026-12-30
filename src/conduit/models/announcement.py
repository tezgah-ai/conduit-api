from datetime import UTC, datetime

from sqlalchemy import DateTime, ForeignKey, Index, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from conduit.models import Base


def _now() -> datetime:
    return datetime.now(UTC)


class Announcement(Base):
    """Yazarın takipçilerine duyurusu.

    Silinen duyurunun metni boşaltılır; kayıt günlük sınır için yayın zamanıyla kalır.
    """

    __tablename__ = "announcements"
    __table_args__ = (Index("ix_announcements_author_id_created_at", "author_id", "created_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    author_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    body: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, server_default=func.now())
