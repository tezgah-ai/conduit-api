from sqlalchemy import ForeignKey
from sqlalchemy.orm import Mapped, mapped_column

from conduit.models import Base


class AuthorMute(Base):
    """`muter_id` kullanıcısı `muted_id` yazarını sessize almıştır."""

    __tablename__ = "author_mutes"

    # Birleşik primary key çifti tekil tutar; iki hesaptan biri silinince kaydı veritabanı siler.
    muter_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    muted_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, index=True)
