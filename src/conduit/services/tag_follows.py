"""Etiket takibi. Etiketin bir makalede geçmesi gerekmez."""
from sqlalchemy.orm import Session

from conduit.models.user import User
from conduit.repositories import tag_follows
from conduit.services.validation import validate_tag


def follow(session: Session, follower: User, tag: str) -> None:
    """Tekrarlanabilir."""
    validate_tag(tag)
    tag_follows.add(session, follower.id, tag)
    tag_follows.save(session)


def unfollow(session: Session, follower: User, tag: str) -> None:
    """Tekrarlanabilir; takip yoksa bir şey değişmez."""
    validate_tag(tag)
    tag_follows.remove(session, follower.id, tag)
    tag_follows.save(session)


def followed(session: Session, user: User) -> list[str]:
    return tag_follows.find_tags(session, user.id)
