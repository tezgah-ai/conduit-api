from sqlalchemy import delete, exists, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from conduit.models.series_follow import SeriesFollow


def add(session: Session, follower_id: int, author_id: int, series_key: str) -> None:
    """Kayıt zaten varsa (aynı anda gelen istek dahil) bir şey değişmez. Commit etmez."""
    query = insert(SeriesFollow).values(follower_id=follower_id, author_id=author_id, series_key=series_key)
    session.execute(query.on_conflict_do_nothing())


def remove(session: Session, follower_id: int, author_id: int, series_key: str) -> None:
    """Commit etmez."""
    session.execute(
        delete(SeriesFollow).where(
            SeriesFollow.follower_id == follower_id,
            SeriesFollow.author_id == author_id,
            SeriesFollow.series_key == series_key,
        )
    )


def remove_all(session: Session, follower_id: int, author_id: int) -> None:
    """`follower_id` kullanıcısının `author_id` kullanıcısının serilerine olan bütün takipleri. Commit etmez."""
    session.execute(
        delete(SeriesFollow).where(SeriesFollow.follower_id == follower_id, SeriesFollow.author_id == author_id)
    )


def is_following(session: Session, follower_id: int, author_id: int, series_key: str) -> bool:
    query = select(
        exists().where(
            SeriesFollow.follower_id == follower_id,
            SeriesFollow.author_id == author_id,
            SeriesFollow.series_key == series_key,
        )
    )
    return session.scalars(query).one()


def save(session: Session) -> None:
    session.commit()
