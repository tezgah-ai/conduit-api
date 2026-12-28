from sqlalchemy import ForeignKey, Text
from sqlalchemy.orm import Mapped, mapped_column

from conduit.models import Base


class TagFollow(Base):
    """`follower_id` kullanıcısı `tag` etiketini takip eder."""

    __tablename__ = "tag_follows"

    # Birleşik primary key çifti tekil tutar.
    follower_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    # Makalenin `tagList` değerindeki haliyle; büyük/küçük harf korunur.
    tag: Mapped[str] = mapped_column(Text, primary_key=True)
