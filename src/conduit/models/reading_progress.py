from sqlalchemy import CheckConstraint, ForeignKey, SmallInteger
from sqlalchemy.orm import Mapped, mapped_column

from conduit.models import Base


class ReadingProgress(Base):
    """`user_id` kullanıcısı `article_id` makalesinde en çok yüzde `progress` kadar ilerlemiştir."""

    __tablename__ = "reading_progress"
    # Hiç okunmamış makalenin satırı olmaz.
    __table_args__ = (CheckConstraint("progress BETWEEN 1 AND 100", name="reading_progress_progress_check"),)

    # Birleşik primary key çifti tekil tutar. Kullanıcı ya da makale silinince kaydı veritabanı siler.
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    # Makale silme `article_id` ile arar; primary key index'i `user_id` ile başladığı için ayrı index gerekir.
    article_id: Mapped[int] = mapped_column(
        ForeignKey("articles.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    progress: Mapped[int] = mapped_column(SmallInteger)
