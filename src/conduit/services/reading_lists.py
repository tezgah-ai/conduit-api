"""Kullanıcının adlandırılmış okuma listeleri; listeyi yalnızca sahibi görür ve değiştirir."""
import unicodedata
from typing import Any

from psycopg.errors import UniqueViolation
from sqlalchemy import Row
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from conduit.core.errors import ApiError
from conduit.models.article import Article
from conduit.models.user import User
from conduit.repositories import articles, reading_lists
from conduit.services.validation import validate_list_name, validate_pagination

TAKEN = "has already been taken"
# `reading_lists.id` sütununun (integer) en büyük değeri.
MAX_ID = 2**31 - 1


def name_key(name: str) -> str:
    """Yalnızca büyük/küçük harfi farklı adlarda aynı olan anahtar; harf eşlemesi Türkçedir (`İ`-`i`, `I`-`ı`)."""
    # NFC, ayrık yazılan `İ`yi (`I` ve üstte nokta) tek karakter yapar.
    return unicodedata.normalize("NFC", name).replace("İ", "i").replace("I", "ı").lower()


def _not_found() -> ApiError:
    return ApiError(404, {"list": ["not found"]})


def _taken() -> ApiError:
    return ApiError(422, {"name": [TAKEN]})


def _get(session: Session, user_id: int, list_id: int) -> Row:
    found = reading_lists.get(session, user_id, list_id)
    if found is None:
        raise _not_found()
    return found


def get(session: Session, user: User, list_id: str) -> Row:
    """Adresteki `list_id` metniyle istenen liste; sayı değilse, yoksa ya da başkasınınsa 404."""
    # Uzunluk `int()`ten önce bakılır: çok uzun string sınırı aşar.
    is_id = list_id.isascii() and list_id.isdigit() and len(list_id) <= len(str(MAX_ID)) and int(list_id) <= MAX_ID
    if not is_id:
        raise _not_found()
    return _get(session, user.id, int(list_id))


def find(session: Session, user: User, slug: str | None) -> list[Row]:
    """Kullanıcının listeleri; `slug` verildiyse her listede `has_article` de vardır.

    Görünmeyen (olmayan, taslak, silinmiş) makale hiçbir listede değildir.
    """
    user_id = user.id
    if slug is None:
        return reading_lists.find(session, user_id)
    # NUL karakteri veritabanına sorulamaz; böyle bir slug zaten yoktur.
    article = None if "\x00" in slug else articles.get_by_slug(session, slug)
    article_id = None if article is None or article.draft else article.id
    return reading_lists.find_with_article(session, user_id, article_id)


def create(session: Session, user: User, body: Any) -> tuple[int, str]:
    """Yeni listenin `(id, name)` değerleri."""
    name = validate_list_name(body)
    list_id = reading_lists.add(session, user.id, name, name_key(name))
    if list_id is None:
        raise _taken()
    return list_id, name


def rename(session: Session, user: User, list_id: str, body: Any) -> Row:
    # Sahiplik kontrolü alan doğrulamasından önce yapılır.
    found_id = get(session, user, list_id).id
    name = validate_list_name(body)
    user_id = user.id
    try:
        reading_lists.rename(session, user_id, found_id, name, name_key(name))
    except IntegrityError as error:
        if not isinstance(error.orig, UniqueViolation):
            raise
        session.rollback()
        raise _taken() from error
    # Liste bu arada silinmiş olabilir.
    return _get(session, user_id, found_id)


def delete(session: Session, user: User, list_id: str) -> None:
    if not reading_lists.remove(session, user.id, get(session, user, list_id).id):
        # Aynı anda gelen başka bir istek listeyi sildi.
        raise _not_found()


def find_articles(
    session: Session, user: User, list_id: str, limit: str | None, offset: str | None
) -> tuple[Row, list[Article], int]:
    """Liste, yazılarının istenen sayfası (son eklenen önce) ve listedeki toplam yazı sayısı."""
    found = get(session, user, list_id)
    page_limit, page_offset = validate_pagination(limit, offset)
    page, total = articles.find_in_reading_list(session, found.id, page_limit, page_offset)
    return found, page, total


def add_article(session: Session, user: User, list_id: int, article: Article) -> Row:
    """Tekrarlanabilir. `list_id`, `get` ile sahipliği doğrulanmış listedir."""
    user_id = user.id
    reading_lists.add_article(session, list_id, article.id)
    # Liste bu arada silinmiş olabilir.
    return _get(session, user_id, list_id)


def remove_article(session: Session, user: User, list_id: int, article: Article) -> Row:
    """Tekrarlanabilir; kayıt yoksa bir şey değişmez. `list_id`, `get` ile sahipliği doğrulanmış listedir."""
    user_id = user.id
    reading_lists.remove_article(session, list_id, article.id)
    return _get(session, user_id, list_id)
