"""Takip edilen yazar grupları; grubu yalnızca sahibi görür ve değiştirir."""
from typing import Any

from psycopg.errors import UniqueViolation
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from conduit.core.errors import ApiError
from conduit.models.article import Article
from conduit.models.user import User
from conduit.repositories import articles, follow_groups, users
from conduit.repositories.follow_groups import Group
from conduit.services.reading_lists import MAX_ID, name_key
from conduit.services.validation import validate_group_name, validate_pagination

MAX_GROUPS = 10
TAKEN = "has already been taken"


def _not_found() -> ApiError:
    return ApiError(404, {"group": ["not found"]})


def _taken() -> ApiError:
    return ApiError(422, {"name": [TAKEN]})


def _get(session: Session, user_id: int, group_id: int) -> Group:
    found = follow_groups.find(session, user_id, group_id)
    if not found:
        raise _not_found()
    return found[0]


def get(session: Session, user: User, group_id: str) -> Group:
    """Adresteki `group_id` metniyle istenen grup; sayı değilse, yoksa ya da başkasınınsa 404."""
    # Uzunluk `int()`ten önce bakılır: çok uzun string sınırı aşar.
    is_id = group_id.isascii() and group_id.isdigit() and len(group_id) <= len(str(MAX_ID)) and int(group_id) <= MAX_ID
    if not is_id:
        raise _not_found()
    return _get(session, user.id, int(group_id))


def find(session: Session, user: User) -> list[Group]:
    return follow_groups.find(session, user.id)


def create(session: Session, user: User, body: Any) -> Group:
    name = validate_group_name(body)
    user_id = user.id
    # Kilit, aynı anda gelen oluşturma isteklerini sıraya sokar; sınır aşılamaz.
    if not users.lock(session, user_id):
        raise ApiError(401, {"token": ["is invalid"]})
    if follow_groups.count(session, user_id) >= MAX_GROUPS:
        raise ApiError(422, {"groups": [f"limit reached (maximum is {MAX_GROUPS})"]})
    group_id = follow_groups.add(session, user_id, name, name_key(name))
    if group_id is None:
        raise _taken()
    return Group(group_id, name, [])


def rename(session: Session, user: User, group_id: str, body: Any) -> Group:
    # Sahiplik kontrolü alan doğrulamasından önce yapılır.
    found_id = get(session, user, group_id).id
    name = validate_group_name(body)
    user_id = user.id
    try:
        follow_groups.rename(session, user_id, found_id, name, name_key(name))
    except IntegrityError as error:
        if not isinstance(error.orig, UniqueViolation):
            raise
        session.rollback()
        raise _taken() from error
    # Grup bu arada silinmiş olabilir.
    return _get(session, user_id, found_id)


def delete(session: Session, user: User, group_id: str) -> None:
    if not follow_groups.remove(session, user.id, get(session, user, group_id).id):
        # Aynı anda gelen başka bir istek grubu sildi.
        raise _not_found()


def add_author(session: Session, user: User, group_id: int, author: User) -> Group:
    """Tekrarlanabilir. `group_id`, `get` ile sahipliği doğrulanmış gruptur. Takip edilmeyen yazar 422."""
    user_id, author_id = user.id, author.id
    # Kilit sırası hesap silmedeki gibidir (önce takip, sonra grup): deadlock olmaz.
    followed = follow_groups.lock_follow(session, user_id, author_id)
    if not follow_groups.lock(session, user_id, group_id):
        raise _not_found()
    if not followed:
        raise ApiError(422, {"author": ["is not followed"]})
    follow_groups.add_author(session, group_id, user_id, author_id)
    # Grup bu arada silinmiş olabilir.
    return _get(session, user_id, group_id)


def remove_author(session: Session, user: User, group_id: int, author: User) -> Group:
    """Tekrarlanabilir; kayıt yoksa bir şey değişmez. `group_id`, `get` ile sahipliği doğrulanmış gruptur."""
    user_id = user.id
    follow_groups.remove_author(session, group_id, author.id)
    return _get(session, user_id, group_id)


def find_articles(
    session: Session, user: User, group_id: str, limit: str | None, offset: str | None
) -> tuple[Group, list[Article], int]:
    """Grup, yazarlarının yazılarının istenen sayfası (en yeni önce) ve toplam yazı sayısı."""
    found = get(session, user, group_id)
    page_limit, page_offset = validate_pagination(limit, offset)
    page, total = articles.find_in_follow_group(session, user.id, found.id, page_limit, page_offset)
    return found, page, total
