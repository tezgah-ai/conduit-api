from datetime import datetime

from sqlalchemy import DateTime, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column

from conduit.models import Base


class ArticleReminder(Base):
    """`user_id` kullanıcısı `article_id` makalesinin `remind_at` anında hatırlatılmasını istemiştir.

    Yalnızca bekleyen hatırlatmalar saklanır: bildirime dönüşen kayıt silinir.
    """

    __tablename__ = "article_reminders"

    # Birleşik primary key çifti tekil tutar. Kullanıcı ya da makale silinince kaydı veritabanı siler.
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    # Makale silme `article_id` ile arar; primary key index'i `user_id` ile başladığı için ayrı index gerekir.
    article_id: Mapped[int] = mapped_column(
        ForeignKey("articles.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    # Zamanı gelenler her okumada bununla aranır.
    remind_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
