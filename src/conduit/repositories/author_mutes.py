from sqlalchemy import delete, exists, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from conduit.models.author_mute import AuthorMute
from conduit.models.user import User


def add(session: Session, muter_id: int, muted_id: int) -> None:
    """Kayıt zaten varsa bir şey değişmez. Commit etmez."""
    session.execute(insert(AuthorMute).values(muter_id=muter_id, muted_id=muted_id).on_conflict_do_nothing())


def remove(session: Session, muter_id: int, muted_id: int) -> None:
    """Commit etmez."""
    session.execute(delete(AuthorMute).where(AuthorMute.muter_id == muter_id, AuthorMute.muted_id == muted_id))


def save(session: Session) -> None:
    session.commit()


def is_muting(session: Session, muter_id: int, muted_id: int) -> bool:
    query = select(exists().where(AuthorMute.muter_id == muter_id, AuthorMute.muted_id == muted_id))
    return session.scalars(query).one()


def find_usernames(session: Session, muter_id: int) -> list[str]:
    """Sessize alınan yazarların adları, alfabetik."""
    query = (
        select(User.username)
        .join(AuthorMute, AuthorMute.muted_id == User.id)
        .where(AuthorMute.muter_id == muter_id)
        .order_by(User.username)
    )
    return list(session.scalars(query))
