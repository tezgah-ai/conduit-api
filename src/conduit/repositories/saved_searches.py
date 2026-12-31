from sqlalchemy import Row, Select, delete, func, insert, select, update
from sqlalchemy.orm import Session

from conduit.models.saved_search import SavedSearch

# Dışarıya verilen değerler.
COLUMNS = (SavedSearch.id, SavedSearch.name, SavedSearch.q, SavedSearch.period, SavedSearch.sort, SavedSearch.notify)


def _of_user(user_id: int) -> Select:
    return select(*COLUMNS).where(SavedSearch.user_id == user_id)


def find(session: Session, user_id: int) -> list[Row]:
    """Kullanıcının aramaları, ilk kaydedilen önce."""
    return list(session.execute(_of_user(user_id).order_by(SavedSearch.id)))


def get(session: Session, user_id: int, search_id: int) -> Row | None:
    """Kullanıcının `search_id` araması; yoksa ya da başkasınınsa `None`."""
    return session.execute(_of_user(user_id).where(SavedSearch.id == search_id)).one_or_none()


def count(session: Session, user_id: int) -> int:
    return session.scalar(select(func.count()).select_from(SavedSearch).where(SavedSearch.user_id == user_id))


def name_taken(session: Session, user_id: int, name_key: str, except_id: int | None = None) -> bool:
    """Anahtar kullanıcının `except_id` dışındaki bir aramasında mı?"""
    query = select(SavedSearch.id).where(SavedSearch.user_id == user_id, SavedSearch.name_key == name_key)
    if except_id is not None:
        query = query.where(SavedSearch.id != except_id)
    return session.scalars(query).first() is not None


def add(session: Session, user_id: int, values: dict[str, str | None]) -> Row:
    """Commit eder."""
    row = session.execute(insert(SavedSearch).values(user_id=user_id, **values).returning(*COLUMNS)).one()
    session.commit()
    return row


def rename(session: Session, user_id: int, search_id: int, name: str, name_key: str) -> Row | None:
    """Commit eder. Kullanıcının böyle bir araması yoksa `None`."""
    query = update(SavedSearch).where(SavedSearch.id == search_id, SavedSearch.user_id == user_id)
    row = session.execute(query.values(name=name, name_key=name_key).returning(*COLUMNS)).one_or_none()
    session.commit()
    return row


def set_notify(session: Session, user_id: int, search_id: int, notify: bool) -> Row | None:
    """Commit eder. Kullanıcının böyle bir araması yoksa `None`."""
    query = update(SavedSearch).where(SavedSearch.id == search_id, SavedSearch.user_id == user_id)
    row = session.execute(query.values(notify=notify).returning(*COLUMNS)).one_or_none()
    session.commit()
    return row


def remove(session: Session, user_id: int, search_id: int) -> bool:
    """Commit eder. Kullanıcının böyle bir araması yoksa `False`."""
    query = delete(SavedSearch).where(SavedSearch.id == search_id, SavedSearch.user_id == user_id)
    removed = session.execute(query.returning(SavedSearch.id)).first() is not None
    session.commit()
    return removed
