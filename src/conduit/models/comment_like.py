from sqlalchemy import ForeignKey
from sqlalchemy.orm import Mapped, mapped_column

from conduit.models import Base


class CommentLike(Base):
    """`user_id` kullanıcısı `comment_id` yorumunu beğenmiştir."""

    __tablename__ = "comment_likes"

    # Birleşik primary key çifti tekil tutar. Kullanıcı ya da yorum silinince kaydı veritabanı siler.
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    # Sayım ve yorum silme `comment_id` ile arar; primary key index'i `user_id` ile başladığı için ayrı index gerekir.
    comment_id: Mapped[int] = mapped_column(
        ForeignKey("comments.id", ondelete="CASCADE"), primary_key=True, index=True
    )
