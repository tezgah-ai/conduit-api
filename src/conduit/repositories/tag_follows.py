from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from conduit.models.tag_follow import TagFollow


def add(session: Session, follower_id: int, tag: str) -> None:
    """Kayıt zaten varsa (aynı anda gelen istek dahil) bir şey değişmez. Commit etmez."""
    query = insert(TagFollow).values(follower_id=follower_id, tag=tag)
    session.execute(query.on_conflict_do_nothing())


def remove(session: Session, follower_id: int, tag: str) -> None:
    """Commit etmez."""
    session.execute(delete(TagFollow).where(TagFollow.follower_id == follower_id, TagFollow.tag == tag))


def find_tags(session: Session, follower_id: int) -> list[str]:
    """Takip edilen etiketler, alfabetik."""
    query = select(TagFollow.tag).where(TagFollow.follower_id == follower_id).order_by(TagFollow.tag)
    return list(session.scalars(query))


def save(session: Session) -> None:
    session.commit()
