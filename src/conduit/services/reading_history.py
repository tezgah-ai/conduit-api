from datetime import datetime
from typing import Any

from sqlalchemy import Row
from sqlalchemy.orm import Session

from conduit.models.user import User
from conduit.repositories import articles, reading_history, users
from conduit.services.validation import validate_history_setting, validate_pagination


def find_page(
    session: Session, user: User, limit: str | None, offset: str | None
) -> tuple[list[Row[tuple[str, str, str, datetime, str | None]]], int]:
    """`user`ın geçmişinin istenen sayfası ve toplam kayıt sayısı; silinmiş makaleler sayılmaz."""
    page_limit, page_offset = validate_pagination(limit, offset)
    found = reading_history.find(session, user.id, page_limit, page_offset)
    return found, reading_history.count(session, user.id)


def set_keep(session: Session, user: User, body: Any) -> bool:
    """Geçmiş tutma ayarını saklar ve döner; var olan kayıtlar silinmez."""
    enabled = validate_history_setting(body)
    user.keep_reading_history = enabled
    users.save(session)
    return enabled


def remove(session: Session, user: User, slug: str) -> None:
    """`slug` makalenin güncel ya da eski `slug`'ıdır; makale ya da kayıt yoksa bir şey değişmez."""
    # NUL karakteri veritabanına sorulamaz; böyle bir slug zaten yoktur.
    article_id = None if "\x00" in slug else articles.slug_owner(session, slug)
    if article_id is not None:
        reading_history.remove(session, user.id, article_id)


def remove_all(session: Session, user: User) -> None:
    reading_history.remove_all(session, user.id)
