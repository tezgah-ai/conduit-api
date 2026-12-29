from sqlalchemy import Boolean, ForeignKey, Text
from sqlalchemy.orm import Mapped, mapped_column

from conduit.models import Base

REPORT_REASONS = ("insult", "harassment", "spam", "other")


class CommentReport(Base):
    """`user_id` kullanıcısı `comment_id` yorumunu `reason` nedeniyle şikâyet etmiştir."""

    __tablename__ = "comment_reports"

    # Birleşik primary key çifti tekil tutar. Kullanıcı ya da yorum silinince kaydı veritabanı siler.
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    # Listeleme, kapatma ve yorum silme `comment_id` ile arar; primary key index'i `user_id` ile başlar.
    comment_id: Mapped[int] = mapped_column(
        ForeignKey("comments.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    reason: Mapped[str] = mapped_column(Text)
    # Makale yazarının kapattığı şikâyet silinmez: aynı kullanıcı yorumu yeniden şikâyet edemez.
    closed: Mapped[bool] = mapped_column(Boolean, default=False)
