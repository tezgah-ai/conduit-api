from sqlalchemy import ForeignKey
from sqlalchemy.orm import Mapped, mapped_column

from conduit.models import Base


class Pin(Base):
    """`user_id` kullanıcısı `article_id` makalesini profiline sabitlemiştir."""

    __tablename__ = "pins"

    # Primary key yalnızca `user_id` olduğu için kullanıcının en fazla bir sabit makalesi olur.
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    article_id: Mapped[int] = mapped_column(ForeignKey("articles.id", ondelete="CASCADE"), index=True)
