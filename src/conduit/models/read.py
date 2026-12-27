from sqlalchemy import CheckConstraint, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from conduit.models import Base


class ArticleRead(Base):
    """`article_id` makalesini bir okuyucu okumuştur: `user_id` kullanıcısı ya da `reader_id` kimlikli ziyaretçi."""

    __tablename__ = "article_reads"
    # `NULL` değerler benzersizlikte eşit sayılmaz; her kısıt yalnızca kendi okuyucu türünü tekil tutar.
    __table_args__ = (
        UniqueConstraint("article_id", "user_id", name="article_reads_article_id_user_id_key"),
        UniqueConstraint("article_id", "reader_id", name="article_reads_article_id_reader_id_key"),
        CheckConstraint("num_nonnulls(user_id, reader_id) = 1", name="article_reads_one_reader_check"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    # Sayım ve makale silme `article_id` ile arar; benzersizlik index'leri `article_id` ile başlar.
    article_id: Mapped[int] = mapped_column(ForeignKey("articles.id", ondelete="CASCADE"))
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    reader_id: Mapped[str | None] = mapped_column(String(64))
