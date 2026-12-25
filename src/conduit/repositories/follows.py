from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from conduit.models.follow import Follow


def add(session: Session, follower_id: int, followed_id: int) -> None:
    """Kayıt zaten varsa (aynı anda gelen istek dahil) bir şey değişmez."""
    session.execute(insert(Follow).values(follower_id=follower_id, followed_id=followed_id).on_conflict_do_nothing())
    session.commit()


def remove(session: Session, follower_id: int, followed_id: int) -> None:
    session.execute(delete(Follow).where(Follow.follower_id == follower_id, Follow.followed_id == followed_id))
    session.commit()


def followed_among(session: Session, follower_id: int, user_ids: set[int]) -> set[int]:
    """`user_ids` içinden `follower_id` kullanıcısının takip ettikleri; tek sorgu."""
    query = select(Follow.followed_id).where(Follow.follower_id == follower_id, Follow.followed_id.in_(user_ids))
    return set(session.scalars(query))
