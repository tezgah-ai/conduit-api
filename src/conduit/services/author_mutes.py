"""Yazarı sessize alma. Takip ve engel kayıtları değişmez, bildirim oluşmaz."""
from sqlalchemy.orm import Session

from conduit.models.user import User
from conduit.repositories import author_mutes


def mute(session: Session, muter: User, muted: User) -> None:
    """Tekrarlanabilir; kullanıcının kendini sessize alması kaydedilmez."""
    if muter.id == muted.id:
        return
    author_mutes.add(session, muter.id, muted.id)
    author_mutes.save(session)


def unmute(session: Session, muter: User, muted: User) -> None:
    """Tekrarlanabilir; kayıt yoksa bir şey değişmez."""
    author_mutes.remove(session, muter.id, muted.id)
    author_mutes.save(session)


def is_muting(session: Session, viewer: User | None, user: User) -> bool:
    """`viewer`, `user`ı sessize aldıysa `True`; oturum yoksa (`None`) `False`."""
    return viewer is not None and author_mutes.is_muting(session, viewer.id, user.id)


def muted(session: Session, user: User) -> list[str]:
    return author_mutes.find_usernames(session, user.id)
