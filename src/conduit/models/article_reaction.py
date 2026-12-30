from sqlalchemy import CheckConstraint, ForeignKey, Text
from sqlalchemy.orm import Mapped, mapped_column

from conduit.models import Base

REACTION_TYPES = ("funny", "thought", "surprised", "moved")


class ArticleReaction(Base):
    """`user_id` kullanıcısının `article_id` makalesine verdiği tek tepki."""

    __tablename__ = "article_reactions"
    __table_args__ = (
        CheckConstraint("type IN ('funny', 'thought', 'surprised', 'moved')", name="ck_article_reactions_type"),
    )

    # Birleşik primary key kullanıcı başına tek tepkiyi sağlar. Kullanıcı ya da makale silinince veritabanı siler.
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    # Sayım `article_id` ile arar; primary key index'i `user_id` ile başladığı için ayrı index gerekir.
    article_id: Mapped[int] = mapped_column(
        ForeignKey("articles.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    # `REACTION_TYPES` değerlerinden biri.
    type: Mapped[str] = mapped_column(Text)
