from collections.abc import Iterable

from sqlalchemy.orm import Session

from conduit.models.user import User
from conduit.repositories import follows


def follow(session: Session, follower: User, followed: User) -> None:
    """Tekrarlanabilir; kullanıcının kendini takibi kaydedilmez."""
    if follower.id != followed.id:
        follows.add(session, follower.id, followed.id)


def unfollow(session: Session, follower: User, followed: User) -> None:
    """Tekrarlanabilir; takip yoksa bir şey değişmez."""
    follows.remove(session, follower.id, followed.id)


def following_ids(session: Session, viewer: User | None, user_ids: Iterable[int]) -> set[int]:
    """`user_ids` içinden `viewer`ın takip ettikleri; oturum yoksa (`None`) boş."""
    ids = set(user_ids)
    if viewer is None or not ids:
        return set()
    return follows.followed_among(session, viewer.id, ids)


def is_following(session: Session, viewer: User | None, user: User) -> bool:
    return user.id in following_ids(session, viewer, [user.id])
