from sqlalchemy import Row, delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from conduit.models.list_share_link import ListShareLink
from conduit.models.reading_list import ReadingList
from conduit.models.user import User


def get_token(session: Session, list_id: int) -> str | None:
    return session.scalars(select(ListShareLink.token).where(ListShareLink.list_id == list_id)).one_or_none()


def add(session: Session, list_id: int, token: str) -> str | None:
    """Listenin linki yoksa `token` ile oluşturur; kalıcı olan token'ı döner.

    Link varsa (aynı anda gelen istek dahil) o korunur. Araya giren bir iptal onu sildiyse `None`.
    """
    query = insert(ListShareLink).values(list_id=list_id, token=token)
    session.execute(query.on_conflict_do_nothing(index_elements=[ListShareLink.list_id]))
    kept = get_token(session, list_id)
    session.commit()
    return kept


def remove(session: Session, list_id: int) -> None:
    """Link yoksa bir şey değişmez."""
    session.execute(delete(ListShareLink).where(ListShareLink.list_id == list_id))
    session.commit()


def find_list(session: Session, token: str) -> Row | None:
    """Linki `token` olan listenin `id`, `name` ve sahibinin `username`, `image` değerleri."""
    # Sahip aynı ifadede okunur; araya giren bir silme listeyi sahipsiz bırakamaz.
    query = (
        select(ReadingList.id, ReadingList.name, User.username, User.image)
        .join(ListShareLink, ListShareLink.list_id == ReadingList.id)
        .join(User, User.id == ReadingList.user_id)
        .where(ListShareLink.token == token)
    )
    return session.execute(query).one_or_none()
