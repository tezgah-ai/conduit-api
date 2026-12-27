from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from conduit.models.pin import Pin


def replace(session: Session, user_id: int, article_id: int) -> None:
    """Kullanıcının sabit makalesini `article_id` yapar.

    Tek ifadedir: aynı anda gelen istekler sıraya girer, kullanıcının tek kaydı kalır.
    """
    query = insert(Pin).values(user_id=user_id, article_id=article_id)
    query = query.on_conflict_do_update(index_elements=[Pin.user_id], set_={"article_id": query.excluded.article_id})
    session.execute(query)
    session.commit()


def remove(session: Session, user_id: int, article_id: int) -> None:
    """Sabit makale `article_id` değilse bir şey değişmez."""
    session.execute(delete(Pin).where(Pin.user_id == user_id, Pin.article_id == article_id))
    session.commit()


def pinned_among(session: Session, article_ids: set[int]) -> set[int]:
    """`article_ids` içinden sabitlenmiş makaleler; tek sorgu."""
    return set(session.scalars(select(Pin.article_id).where(Pin.article_id.in_(article_ids))))
