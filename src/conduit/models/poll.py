from sqlalchemy import ForeignKey, Text
from sqlalchemy.orm import Mapped, mapped_column

from conduit.models import Base


class Poll(Base):
    """Makalenin anketi; bir makalede en çok bir anket vardır. Makale silinince veritabanı siler."""

    __tablename__ = "polls"

    id: Mapped[int] = mapped_column(primary_key=True)
    article_id: Mapped[int] = mapped_column(ForeignKey("articles.id", ondelete="CASCADE"), unique=True)
    question: Mapped[str] = mapped_column(Text)


class PollOption(Base):
    """Anketin seçeneği; `id` değerleri yeniden kullanılmaz. Anket silinince veritabanı siler."""

    __tablename__ = "poll_options"

    id: Mapped[int] = mapped_column(primary_key=True)
    poll_id: Mapped[int] = mapped_column(ForeignKey("polls.id", ondelete="CASCADE"), index=True)
    # Yazarın gönderdiği sıra.
    position: Mapped[int] = mapped_column()
    text: Mapped[str] = mapped_column(Text)


class PollVote(Base):
    """`user_id` kullanıcısının ankete verdiği oy; anket, kullanıcı ya da seçenek silinince veritabanı siler."""

    __tablename__ = "poll_votes"

    # Birleşik primary key kullanıcı başına tek oyu sağlar.
    poll_id: Mapped[int] = mapped_column(ForeignKey("polls.id", ondelete="CASCADE"), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, index=True)
    option_id: Mapped[int] = mapped_column(ForeignKey("poll_options.id", ondelete="CASCADE"), index=True)
