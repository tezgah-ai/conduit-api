from sqlalchemy import ForeignKey
from sqlalchemy.orm import Mapped, mapped_column

from conduit.models import Base


class Favorite(Base):
    """`user_id` kullanıcısı `article_id` makalesini favorilerine eklemiştir."""

    __tablename__ = "favorites"

    # Birleşik primary key çifti tekil tutar.
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), primary_key=True)
    # Sayım ve makale silme `article_id` ile arar; primary key index'i `user_id` ile başladığı için ayrı index gerekir.
    article_id: Mapped[int] = mapped_column(
        ForeignKey("articles.id", ondelete="CASCADE"), primary_key=True, index=True
    )
