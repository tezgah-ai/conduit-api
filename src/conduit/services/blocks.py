from sqlalchemy.orm import Session

from conduit.models.user import User
from conduit.repositories import articles, blocks, follows, series_follows, users
from conduit.services import notifications


def block(session: Session, blocker: User, blocked: User) -> None:
    """Tekrarlanabilir; kullanıcının kendini engellemesi kaydedilmez.

    İki yöndeki yazar ve seri takipleri ile takip bildirimleri engel kaydıyla aynı transaction'da kaldırılır.
    """
    if blocker.id == blocked.id:
        return
    # Yayın zamanı engellemeden önce olan makale bildirilir. Yayımlama commit ettiği için kilitten önce yapılır.
    articles.publish_due(session)
    users.lock_pair(session, blocker.id, blocked.id)
    blocks.add(session, blocker.id, blocked.id)
    for follower, followed in ((blocker, blocked), (blocked, blocker)):
        follows.remove(session, follower.id, followed.id)
        series_follows.remove_all(session, follower.id, followed.id)
        notifications.unfollowed(session, follower, followed)
    blocks.save(session)


def unblock(session: Session, blocker: User, blocked: User) -> None:
    """Tekrarlanabilir; engel yoksa bir şey değişmez. Eski takipler geri gelmez."""
    blocks.remove(session, blocker.id, blocked.id)
    blocks.save(session)


def is_blocking(session: Session, viewer: User | None, user: User) -> bool:
    """`viewer`, `user`ı engelliyorsa `True`; oturum yoksa (`None`) `False`."""
    return viewer is not None and blocks.is_blocking(session, viewer.id, user.id)
