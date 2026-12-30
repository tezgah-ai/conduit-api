"""Haftalık okuma hedefi: yalnızca sahibinin."""
from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from conduit.core.errors import ApiError
from conduit.models.user import User
from conduit.repositories import users
from conduit.services import reading_summary
from conduit.services.validation import validate_reading_goal


def progress(session: Session, user: User, now: datetime) -> dict[str, Any]:
    """Hedef, `now`ın haftasında okunan yazı sayısı ve geçmiş tutma ayarı.

    Hesap okuma sırasında silinirse 401: yarım veri dönmez.
    """
    found = {
        "goal": user.weekly_reading_goal,
        "articlesCount": reading_summary.weekly(session, user, now)[0]["articlesCount"],
        "enabled": user.keep_reading_history,
    }
    # Okumalardan sonra: hesap hâlâ varsa sayı eksiksizdir.
    if not users.exists(session, user.id):
        raise ApiError(401, {"token": ["is invalid"]})
    return found


def set_goal(session: Session, user: User, body: Any) -> None:
    user.weekly_reading_goal = validate_reading_goal(body)
    users.save(session)


def remove(session: Session, user: User) -> None:
    """Hedef yoksa bir şey değişmez."""
    user.weekly_reading_goal = None
    users.save(session)
