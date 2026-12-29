from datetime import datetime

from sqlalchemy import Row, delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from conduit.models.article import Article
from conduit.models.article_note import ArticleNote
from conduit.models.user import User


def find_body(session: Session, user_id: int, article_id: int) -> str | None:
    query = select(ArticleNote.body).where(ArticleNote.user_id == user_id, ArticleNote.article_id == article_id)
    return session.scalars(query).one_or_none()


def find_page(
    session: Session, user_id: int, words: list[str], limit: int, offset: int
) -> tuple[list[Row[tuple[str, datetime, str, str, str]]], int]:
    """`user_id` kullanıcısının, metninde bütün `words` geçen notlarının istenen dilimi ve toplam sayısı.

    Silinmiş makalelerin notları sayılmaz. Son kaydedilen önce gelir. Her satır not metni, kayıt zamanı ve
    makalenin `slug`, `title`, yazar adı değerleridir; hepsi tek sorguda okunur.
    """
    conditions = [ArticleNote.user_id == user_id, Article.deleted_at.is_(None)]
    # `autoescape`, kelimedeki `LIKE` özel karakterlerini düz metin yapar.
    conditions.extend(ArticleNote.body.icontains(word, autoescape=True) for word in words)
    total = session.scalar(
        select(func.count())
        .select_from(ArticleNote)
        .join(Article, Article.id == ArticleNote.article_id)
        .where(*conditions)
    )
    query = (
        select(ArticleNote.body, ArticleNote.updated_at, Article.slug, Article.title, User.username)
        .join(Article, Article.id == ArticleNote.article_id)
        .join(User, User.id == Article.author_id)
        .where(*conditions)
        .order_by(ArticleNote.updated_at.desc(), ArticleNote.article_id.desc())
        .limit(limit)
        .offset(offset)
    )
    return list(session.execute(query)), total


def save(session: Session, user_id: int, article_id: int, body: str) -> None:
    """Notu yazar ya da değiştirir. Tek sorgudur: aynı anda gelen isteklerde de tek not kalır."""
    # `now()` transaction'ın başlangıcıdır; kayıt anı için `clock_timestamp()` kullanılır.
    query = insert(ArticleNote).values(
        user_id=user_id, article_id=article_id, body=body, updated_at=func.clock_timestamp()
    )
    query = query.on_conflict_do_update(
        index_elements=[ArticleNote.user_id, ArticleNote.article_id],
        set_={"body": query.excluded.body, "updated_at": query.excluded.updated_at},
    )
    session.execute(query)
    session.commit()


def remove(session: Session, user_id: int, article_id: int) -> None:
    """Not yoksa bir şey yapmaz."""
    session.execute(delete(ArticleNote).where(ArticleNote.user_id == user_id, ArticleNote.article_id == article_id))
    session.commit()
