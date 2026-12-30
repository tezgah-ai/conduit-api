from datetime import UTC, datetime

from sqlalchemy import Row, delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from conduit.models.article import Article
from conduit.models.reading_history import ReadingHistory
from conduit.models.user import User


def save(session: Session, user_id: int, article_id: int) -> None:
    """Kaydı ekler; varsa (aynı anda gelen istek dahil) okunma zamanını günceller."""
    now = datetime.now(UTC)
    query = insert(ReadingHistory).values(user_id=user_id, article_id=article_id, read_at=now)
    session.execute(
        query.on_conflict_do_update(
            index_elements=[ReadingHistory.user_id, ReadingHistory.article_id], set_={"read_at": now}
        )
    )
    session.commit()


def find(
    session: Session, user_id: int, limit: int | None = None, offset: int = 0
) -> list[Row[tuple[str, str, str, datetime, str | None]]]:
    """Silinmemiş makalelerin `(slug, title, username, read_at, content_warning)` değerleri, son okunan önce.

    `username` makalenin yazarıdır; `limit` `None` ise bütün kayıtlar döner.
    """
    query = (
        select(Article.slug, Article.title, User.username, ReadingHistory.read_at, Article.content_warning)
        .join(ReadingHistory, ReadingHistory.article_id == Article.id)
        .join(User, User.id == Article.author_id)
        .where(ReadingHistory.user_id == user_id, Article.deleted_at.is_(None))
        .order_by(ReadingHistory.read_at.desc(), Article.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return list(session.execute(query))


def find_since(session: Session, user_id: int, since: datetime) -> list[Row[tuple[datetime, list[str], str]]]:
    """`since` anından beri okunan silinmemiş makalelerin `(read_at, tag_list, username)` değerleri.

    Tek sorgudur: okuma sırasında silinen makale ya da yazar sonucu yarım bırakamaz.
    """
    query = (
        select(ReadingHistory.read_at, Article.tag_list, User.username)
        .join(Article, Article.id == ReadingHistory.article_id)
        .join(User, User.id == Article.author_id)
        .where(ReadingHistory.user_id == user_id, ReadingHistory.read_at >= since, Article.deleted_at.is_(None))
    )
    return list(session.execute(query))


def count(session: Session, user_id: int) -> int:
    """Silinmemiş makalelerin kayıt sayısı."""
    query = (
        select(func.count())
        .select_from(ReadingHistory)
        .join(Article, Article.id == ReadingHistory.article_id)
        .where(ReadingHistory.user_id == user_id, Article.deleted_at.is_(None))
    )
    return session.scalars(query).one()


def remove(session: Session, user_id: int, article_id: int) -> None:
    """Kayıt yoksa bir şey değişmez."""
    query = delete(ReadingHistory).where(ReadingHistory.user_id == user_id, ReadingHistory.article_id == article_id)
    session.execute(query)
    session.commit()


def remove_all(session: Session, user_id: int) -> None:
    """Silinmiş makalelerin kayıtları dahil hepsini siler."""
    session.execute(delete(ReadingHistory).where(ReadingHistory.user_id == user_id))
    session.commit()
