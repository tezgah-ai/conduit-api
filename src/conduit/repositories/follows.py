from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from conduit.models.follow import Follow


def add(session: Session, follower_id: int, followed_id: int) -> bool:
    """Yeni kayıt eklendiyse `True`; kayıt zaten varsa (aynı anda gelen istek dahil) bir şey değişmez.

    Commit etmez: bildirim aynı transaction'da yazılır.
    """
    query = insert(Follow).values(follower_id=follower_id, followed_id=followed_id).on_conflict_do_nothing()
    return session.execute(query.returning(Follow.follower_id)).first() is not None


def remove(session: Session, follower_id: int, followed_id: int) -> None:
    """Commit etmez: bildirim aynı transaction'da silinir."""
    session.execute(delete(Follow).where(Follow.follower_id == follower_id, Follow.followed_id == followed_id))


def save(session: Session) -> None:
    session.commit()


def count_followers(session: Session, followed_id: int) -> int:
    query = select(func.count()).select_from(Follow).where(Follow.followed_id == followed_id)
    return session.scalars(query).one()


def followed_among(session: Session, follower_id: int, user_ids: set[int]) -> set[int]:
    """`user_ids` içinden `follower_id` kullanıcısının takip ettikleri; tek sorgu."""
    query = select(Follow.followed_id).where(Follow.follower_id == follower_id, Follow.followed_id.in_(user_ids))
    return set(session.scalars(query))
