from sqlalchemy import ForeignKey, Text
from sqlalchemy.orm import Mapped, mapped_column

from conduit.models import Base


class ListShareLink(Base):
    """`list_id` okuma listesinin paylaşım linki; `token`ı bilen herkes listeyi okuyabilir."""

    __tablename__ = "list_share_links"

    # Primary key liste başına tek link tutar. Liste (ya da sahibinin hesabı) silinince kaydı veritabanı siler.
    list_id: Mapped[int] = mapped_column(
        ForeignKey("reading_lists.id", ondelete="CASCADE"), primary_key=True, autoincrement=False
    )
    token: Mapped[str] = mapped_column(Text, unique=True)
