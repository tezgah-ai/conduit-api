from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from conduit.models.favorite import Favorite


def add(session: Session, user_id: int, article_id: int) -> None:
    """Kayıt zaten varsa (aynı anda gelen istek dahil) bir şey değişmez."""
    session.execute(insert(Favorite).values(user_id=user_id, article_id=article_id).on_conflict_do_nothing())
    session.commit()


def remove(session: Session, user_id: int, article_id: int) -> None:
    session.execute(delete(Favorite).where(Favorite.user_id == user_id, Favorite.article_id == article_id))
    session.commit()


def counts_by_article(session: Session, article_ids: set[int]) -> dict[int, int]:
    """`article_ids` içinden favorilenmiş olanların favori sayıları; tek sorgu."""
    query = (
        select(Favorite.article_id, func.count())
        .where(Favorite.article_id.in_(article_ids))
        .group_by(Favorite.article_id)
    )
    return {article_id: count for article_id, count in session.execute(query)}


def favorited_among(session: Session, user_id: int, article_ids: set[int]) -> set[int]:
    """`article_ids` içinden `user_id` kullanıcısının favorilediği makaleler; tek sorgu."""
    query = select(Favorite.article_id).where(Favorite.user_id == user_id, Favorite.article_id.in_(article_ids))
    return set(session.scalars(query))
