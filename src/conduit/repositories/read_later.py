from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from conduit.models.read_later import ReadLater


def add(session: Session, user_id: int, article_id: int) -> None:
    """Kayıt zaten varsa (aynı anda gelen istek dahil) bir şey değişmez; ilk kaydedilme zamanı korunur."""
    session.execute(insert(ReadLater).values(user_id=user_id, article_id=article_id).on_conflict_do_nothing())
    session.commit()


def remove(session: Session, user_id: int, article_id: int) -> None:
    """Kayıt yoksa bir şey değişmez."""
    session.execute(delete(ReadLater).where(ReadLater.user_id == user_id, ReadLater.article_id == article_id))
    session.commit()


def saved_among(session: Session, user_id: int, article_ids: set[int]) -> set[int]:
    """`article_ids` içinden `user_id` kullanıcısının okuma listesindeki makaleler; tek sorgu."""
    query = select(ReadLater.article_id).where(ReadLater.user_id == user_id, ReadLater.article_id.in_(article_ids))
    return set(session.scalars(query))
