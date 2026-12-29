from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from conduit.models.tag_mute import TagMute


def add(session: Session, user_id: int, tag: str) -> None:
    """Kayıt zaten varsa bir şey değişmez. Commit etmez."""
    query = insert(TagMute).values(user_id=user_id, tag=tag)
    session.execute(query.on_conflict_do_nothing())


def remove(session: Session, user_id: int, tag: str) -> None:
    """Commit etmez."""
    session.execute(delete(TagMute).where(TagMute.user_id == user_id, TagMute.tag == tag))


def find_tags(session: Session, user_id: int) -> list[str]:
    """Susturulan etiketler, alfabetik."""
    query = select(TagMute.tag).where(TagMute.user_id == user_id).order_by(TagMute.tag)
    return list(session.scalars(query))


def save(session: Session) -> None:
    session.commit()
