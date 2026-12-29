from sqlalchemy import ForeignKey, Text
from sqlalchemy.orm import Mapped, mapped_column

from conduit.models import Base


class ArticleNote(Base):
    """`user_id` kullanıcısının `article_id` makalesine yazdığı, yalnızca kendisinin gördüğü not."""

    __tablename__ = "article_notes"

    # Birleşik primary key çifti tekil tutar. Kullanıcı ya da makale silinince notu veritabanı siler.
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    # Makale silme `article_id` ile arar; primary key index'i `user_id` ile başladığı için ayrı index gerekir.
    article_id: Mapped[int] = mapped_column(
        ForeignKey("articles.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    body: Mapped[str] = mapped_column(Text)
