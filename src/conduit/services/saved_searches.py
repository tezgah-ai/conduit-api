"""Kullanıcının kayıtlı aramaları; aramayı yalnızca sahibi görür ve değiştirir."""
from typing import Any

from sqlalchemy import Row
from sqlalchemy.orm import Session

from conduit.core.errors import ApiError
from conduit.models.user import User
from conduit.repositories import articles, saved_searches, users
from conduit.services.reading_lists import name_key
from conduit.services.validation import (
    parse_id,
    validate_saved_search,
    validate_saved_search_name,
    validate_saved_search_notify,
)

# Bir kullanıcının en çok kayıtlı arama sayısı.
MAX_SEARCHES = 10


def _not_found() -> ApiError:
    return ApiError(404, {"savedSearch": ["not found"]})


def _taken() -> ApiError:
    return ApiError(422, {"searchName": ["has already been taken"]})


def _lock(session: Session, user_id: int) -> None:
    """Aynı kullanıcının kaydetme ve ad değiştirme istekleri sıraya girer: ad tekliği ve sınır aşılmaz."""
    if not users.lock(session, user_id):
        # Hesap bu arada silindi.
        raise ApiError(401, {"token": ["is invalid"]})


def find(session: Session, user: User) -> list[Row]:
    return saved_searches.find(session, user.id)


def create(session: Session, user: User, body: Any) -> Row:
    values = validate_saved_search(body)
    key = name_key(values["name"])
    user_id = user.id
    _lock(session, user_id)
    # Ad hatası sınırdan önce bildirilir.
    if saved_searches.name_taken(session, user_id, key):
        raise _taken()
    if saved_searches.count(session, user_id) >= MAX_SEARCHES:
        raise ApiError(422, {"savedSearches": ["limit reached"]})
    return saved_searches.add(session, user_id, {**values, "name_key": key})


def rename(session: Session, user: User, search_id: str, body: Any) -> Row:
    user_id = user.id
    found_id = parse_id(search_id)
    _lock(session, user_id)
    # Sahiplik kontrolü alan doğrulamasından önce yapılır.
    if found_id is None or saved_searches.get(session, user_id, found_id) is None:
        raise _not_found()
    name = validate_saved_search_name(body)
    key = name_key(name)
    if saved_searches.name_taken(session, user_id, key, except_id=found_id):
        raise _taken()
    renamed = saved_searches.rename(session, user_id, found_id, name, key)
    if renamed is None:
        # Aynı anda gelen başka bir istek aramayı sildi.
        raise _not_found()
    return renamed


def set_notify(session: Session, user: User, search_id: str, body: Any) -> Row:
    user_id = user.id
    found_id = parse_id(search_id)
    # Yayın zamanı gelmiş makale eski ayarla bildirilir.
    articles.publish_due(session)
    # Sahiplik kontrolü alan doğrulamasından önce yapılır.
    if found_id is None or saved_searches.get(session, user_id, found_id) is None:
        raise _not_found()
    notify = validate_saved_search_notify(body)
    changed = saved_searches.set_notify(session, user_id, found_id, notify)
    if changed is None:
        # Aynı anda gelen başka bir istek aramayı sildi.
        raise _not_found()
    return changed


def delete(session: Session, user: User, search_id: str) -> None:
    user_id = user.id
    found_id = parse_id(search_id)
    # Yayın zamanı gelmiş makale, arama silinmeden bildirilir.
    articles.publish_due(session)
    if found_id is None or not saved_searches.remove(session, user_id, found_id):
        raise _not_found()
