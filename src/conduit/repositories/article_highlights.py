from datetime import datetime

from sqlalchemy import Row, delete, func, select
from sqlalchemy.orm import Session

from conduit.models.article import Article
from conduit.models.article_highlight import ArticleHighlight
from conduit.models.user import User


def find_all(session: Session, user_id: int, article_id: int) -> list[ArticleHighlight]:
    """Saklanma sırasıyla."""
    query = (
        select(ArticleHighlight)
        .where(ArticleHighlight.user_id == user_id, ArticleHighlight.article_id == article_id)
        .order_by(ArticleHighlight.id)
    )
    return list(session.scalars(query))


def find_page(
    session: Session, user_id: int, words: list[str], limit: int, offset: int
) -> tuple[list[Row[tuple[str, datetime, str, str, str]]], int]:
    """`user_id` kullanıcısının, metninde bütün `words` geçen cümlelerinin istenen dilimi ve toplam sayısı.

    Silinmiş makalelerin cümleleri sayılmaz. Son saklanan önce gelir. Her satır cümle, saklanma zamanı ve
    makalenin `slug`, `title`, yazar adı değerleridir; hepsi tek sorguda okunur.
    """
    conditions = [ArticleHighlight.user_id == user_id, Article.deleted_at.is_(None)]
    # `autoescape`, kelimedeki `LIKE` özel karakterlerini düz metin yapar.
    conditions.extend(ArticleHighlight.text.icontains(word, autoescape=True) for word in words)
    total = session.scalar(
        select(func.count())
        .select_from(ArticleHighlight)
        .join(Article, Article.id == ArticleHighlight.article_id)
        .where(*conditions)
    )
    query = (
        select(ArticleHighlight.text, ArticleHighlight.created_at, Article.slug, Article.title, User.username)
        .join(Article, Article.id == ArticleHighlight.article_id)
        .join(User, User.id == Article.author_id)
        .where(*conditions)
        .order_by(ArticleHighlight.created_at.desc(), ArticleHighlight.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return list(session.execute(query)), total


def find_same(session: Session, user_id: int, article_id: int, text: str, occurrence: int) -> ArticleHighlight | None:
    query = select(ArticleHighlight).where(
        ArticleHighlight.user_id == user_id,
        ArticleHighlight.article_id == article_id,
        ArticleHighlight.text == text,
        ArticleHighlight.occurrence == occurrence,
    )
    return session.scalars(query).one_or_none()


def count(session: Session, user_id: int, article_id: int) -> int:
    query = (
        select(func.count())
        .select_from(ArticleHighlight)
        .where(ArticleHighlight.user_id == user_id, ArticleHighlight.article_id == article_id)
    )
    return session.scalar(query)


def add(session: Session, highlight: ArticleHighlight) -> None:
    """Commit sonrası nesne yeniden okunmaz: okuma başarısız olursa istek baştan çalışıp ikinci kez yazardı."""
    session.add(highlight)
    session.expire_on_commit = False
    session.commit()


def remove(session: Session, user_id: int, article_id: int, highlight_id: int) -> None:
    """Kullanıcının bu makalede böyle bir cümlesi yoksa bir şey yapmaz."""
    session.execute(
        delete(ArticleHighlight).where(
            ArticleHighlight.id == highlight_id,
            ArticleHighlight.user_id == user_id,
            ArticleHighlight.article_id == article_id,
        )
    )
    session.commit()
