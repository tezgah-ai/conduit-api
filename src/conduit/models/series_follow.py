from sqlalchemy import ForeignKey, Index, Text
from sqlalchemy.orm import Mapped, mapped_column

from conduit.models import Base


class SeriesFollow(Base):
    """`follower_id` kullanıcısı `author_id` kullanıcısının `series_key` anahtarlı serisini takip eder."""

    __tablename__ = "series_follows"
    # Bildirim alıcıları ve takipçi sayısı seriye göre aranır.
    __table_args__ = (Index("ix_series_follows_author_id_series_key", "author_id", "series_key"),)

    # Birleşik primary key üçlüyü tekil tutar.
    follower_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    author_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    # Seri adının karşılaştırma anahtarı (`services.series.series_key`).
    series_key: Mapped[str] = mapped_column(Text, primary_key=True)
