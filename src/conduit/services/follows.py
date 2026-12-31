from collections.abc import Iterable

from sqlalchemy.orm import Session

from conduit.core.errors import ApiError
from conduit.models.user import User
from conduit.repositories import articles, blocks, exports, follows, users
from conduit.services import notifications

COMMON_FOLLOWER_NAMES = 3


def follow(session: Session, follower: User, followed: User) -> None:
    """Tekrarlanabilir; kullanıcının kendini takibi kaydedilmez. İkisinden biri ötekini engelliyorsa 403."""
    if follower.id == followed.id:
        return
    # Yayın zamanı takipten önce olan makale yeni takipçiye bildirilmez.
    articles.publish_due(session)
    # Kilit engel kontrolünden önce alınır: aynı anda gelen engelleme takip kaydını kaçırmaz.
    users.lock_pair(session, follower.id, followed.id)
    if blocks.exists_between(session, follower.id, followed.id):
        raise ApiError(403, {"profile": ["blocked"]})
    if follows.add(session, follower.id, followed.id):
        notifications.followed(session, follower, followed)
    follows.save(session)


def unfollow(session: Session, follower: User, followed: User) -> None:
    """Tekrarlanabilir; takip yoksa bir şey değişmez."""
    # Yayın zamanı takibi bırakmadan önce olan makalenin bildirimi kaybolmaz.
    articles.publish_due(session)
    follows.remove(session, follower.id, followed.id)
    notifications.unfollowed(session, follower, followed)
    follows.save(session)


def followers_count(session: Session, user: User) -> int:
    return follows.count_followers(session, user.id)


def following_usernames(session: Session, user: User) -> list[str]:
    """`user`ın takip ettiklerinin adları, username sırasıyla."""
    return exports.following(session, user.id)


def common_followers(session: Session, viewer: User | None, user: User) -> tuple[int, list[str]]:
    """`viewer`ın takip ettiklerinden `user`ı takip edenlerin sayısı ve ilk adları.

    Oturum yoksa (`None`) ya da kendi profiliyse boş.
    """
    if viewer is None or viewer.id == user.id:
        return 0, []
    return follows.common_followers(session, viewer.id, user.id, COMMON_FOLLOWER_NAMES)


def following_ids(session: Session, viewer: User | None, user_ids: Iterable[int]) -> set[int]:
    """`user_ids` içinden `viewer`ın takip ettikleri; oturum yoksa (`None`) boş."""
    ids = set(user_ids)
    if viewer is None or not ids:
        return set()
    return follows.followed_among(session, viewer.id, ids)


def is_following(session: Session, viewer: User | None, user: User) -> bool:
    return user.id in following_ids(session, viewer, [user.id])
