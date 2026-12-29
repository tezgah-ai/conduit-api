"""Etiket takibi. Etiketin bir makalede geçmesi gerekmez."""
from sqlalchemy.orm import Session

from conduit.models.user import User
from conduit.repositories import tag_follows, tag_mutes, users
from conduit.services.validation import validate_tag


def follow(session: Session, follower: User, tag: str) -> None:
    """Tekrarlanabilir; etiketin susturması aynı transaction'da kaldırılır."""
    validate_tag(tag)
    # Aynı kullanıcının takip ve susturma istekleri sıraya girer; ikisi birlikte kalmaz.
    users.lock(session, follower.id)
    tag_follows.add(session, follower.id, tag)
    tag_mutes.remove(session, follower.id, tag)
    tag_follows.save(session)


def unfollow(session: Session, follower: User, tag: str) -> None:
    """Tekrarlanabilir; takip yoksa bir şey değişmez."""
    validate_tag(tag)
    tag_follows.remove(session, follower.id, tag)
    tag_follows.save(session)


def followed(session: Session, user: User) -> list[str]:
    return tag_follows.find_tags(session, user.id)
