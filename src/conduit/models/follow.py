from sqlalchemy import ForeignKey
from sqlalchemy.orm import Mapped, mapped_column

from conduit.models import Base


class Follow(Base):
    """`follower_id` kullanıcısı `followed_id` kullanıcısını takip eder."""

    __tablename__ = "follows"

    # Birleşik primary key çifti tekil tutar.
    follower_id: Mapped[int] = mapped_column(ForeignKey("users.id"), primary_key=True)
    followed_id: Mapped[int] = mapped_column(ForeignKey("users.id"), primary_key=True)
