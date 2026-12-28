from sqlalchemy import ForeignKey, Text
from sqlalchemy.orm import Mapped, mapped_column

from conduit.models import Base


class ShareLink(Base):
    """`article_id` makalesinin paylaşım linki; `token`ı bilen herkes makaleyi okuyabilir."""

    __tablename__ = "share_links"

    # Primary key makale başına tek link tutar. Makale kalıcı silinince kaydı veritabanı siler.
    article_id: Mapped[int] = mapped_column(
        ForeignKey("articles.id", ondelete="CASCADE"), primary_key=True, autoincrement=False
    )
    token: Mapped[str] = mapped_column(Text, unique=True)
