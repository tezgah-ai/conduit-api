"""Okuma listesinin paylaşım linki; yönetim fonksiyonlarındaki `list_id` sahipliği doğrulanmış listedir."""
import secrets

from sqlalchemy import Row
from sqlalchemy.orm import Session

from conduit.core.errors import ApiError
from conduit.models.article import Article
from conduit.repositories import articles, list_share_links
from conduit.services.share_links import TOKEN_BYTES
from conduit.services.validation import validate_pagination


def get_token(session: Session, list_id: int) -> str | None:
    return list_share_links.get_token(session, list_id)


def create(session: Session, list_id: int) -> str:
    """Listenin linkinin token'ı; link varsa aynısı döner."""
    while True:
        token = list_share_links.add(session, list_id, secrets.token_urlsafe(TOKEN_BYTES))
        if token is not None:
            return token


def revoke(session: Session, list_id: int) -> None:
    """Tekrarlanabilir."""
    list_share_links.remove(session, list_id)


def find_shared(
    session: Session, token: str, limit: str | None, offset: str | None
) -> tuple[Row, list[Article], int]:
    """Linki `token` olan liste, yazılarının istenen sayfası ve toplam yazı sayısı; link yoksa 404."""
    # NUL karakteri veritabanına sorulamaz; böyle bir token zaten yoktur.
    found = None if "\x00" in token else list_share_links.find_list(session, token)
    if found is None:
        raise ApiError(404, {"shareLink": ["not found"]})
    page_limit, page_offset = validate_pagination(limit, offset)
    # Sıra ve süzme sahibin liste sayfasındakiyle aynıdır.
    page, total = articles.find_in_reading_list(session, found.id, page_limit, page_offset)
    return found, page, total
