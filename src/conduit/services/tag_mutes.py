"""Etiket susturma. Etiketin bir makalede geçmesi gerekmez."""
from sqlalchemy.orm import Session

from conduit.models.user import User
from conduit.repositories import tag_follows, tag_mutes, users
from conduit.services.validation import validate_tag


def mute(session: Session, user: User, tag: str) -> None:
    """Tekrarlanabilir; etiketin takibi aynı transaction'da bırakılır."""
    validate_tag(tag)
    # Aynı kullanıcının takip ve susturma istekleri sıraya girer; ikisi birlikte kalmaz.
    users.lock(session, user.id)
    tag_mutes.add(session, user.id, tag)
    tag_follows.remove(session, user.id, tag)
    tag_mutes.save(session)


def unmute(session: Session, user: User, tag: str) -> None:
    """Tekrarlanabilir; susturma yoksa bir şey değişmez. Eski takip geri gelmez."""
    validate_tag(tag)
    tag_mutes.remove(session, user.id, tag)
    tag_mutes.save(session)


def muted(session: Session, user: User) -> list[str]:
    return tag_mutes.find_tags(session, user.id)
