from sqlalchemy import ForeignKey
from sqlalchemy.orm import Mapped, mapped_column

from conduit.models import Base


class Block(Base):
    """`blocker_id` kullanıcısı `blocked_id` kullanıcısını engellemiştir."""

    __tablename__ = "blocks"

    # Birleşik primary key çifti tekil tutar; iki hesaptan biri silinince kaydı veritabanı siler.
    blocker_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    blocked_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, index=True)
