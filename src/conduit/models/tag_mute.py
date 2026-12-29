from sqlalchemy import ForeignKey, Text
from sqlalchemy.orm import Mapped, mapped_column

from conduit.models import Base


class TagMute(Base):
    """`user_id` kullanıcısı `tag` etiketini susturmuştur."""

    __tablename__ = "tag_mutes"

    # Birleşik primary key çifti tekil tutar.
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    # Makalenin `tagList` değerindeki haliyle; büyük/küçük harf korunur.
    tag: Mapped[str] = mapped_column(Text, primary_key=True)
