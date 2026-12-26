from sqlalchemy import func, select
from sqlalchemy.orm import Session

from conduit.models.user import User


def get_by_id(session: Session, user_id: int) -> User | None:
    return session.get(User, user_id)


def get_by_username(session: Session, username: str) -> User | None:
    return session.scalars(select(User).where(User.username == username)).one_or_none()


def get_by_username_ignoring_case(session: Session, username: str) -> User | None:
    """Teklik kontrolü içindir; profil araması birebir eşleşen `get_by_username`i kullanır."""
    query = select(User).where(func.lower(User.username) == func.lower(username))
    return session.scalars(query).one_or_none()


def get_by_email(session: Session, email: str) -> User | None:
    """Harf büyüklüğüne bakmadan arar."""
    return session.scalars(select(User).where(func.lower(User.email) == func.lower(email))).one_or_none()


def add(session: Session, user: User) -> None:
    session.add(user)
    session.commit()


def save(session: Session) -> None:
    """Session'daki kullanıcı değişikliklerini kalıcı yapar."""
    session.commit()
