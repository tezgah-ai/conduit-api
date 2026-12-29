"""Kullanıcının makaleye yazdığı kişisel not. Küfür filtresinden geçmez, bildirim üretmez."""
from datetime import datetime
from typing import Any

from sqlalchemy import Row
from sqlalchemy.orm import Session

from conduit.models.article import Article
from conduit.models.user import User
from conduit.repositories import article_notes
from conduit.services.validation import validate_note_body, validate_pagination, validate_search


def get(session: Session, user: User, article: Article) -> str | None:
    """`user`ın notunun metni; notu yoksa `None`."""
    return article_notes.find_body(session, user.id, article.id)


def find_own(
    session: Session, user: User, q: str | None, limit: str | None, offset: str | None
) -> tuple[list[Row[tuple[str, datetime, str, str, str]]], int]:
    """`user`ın not listesinin istenen sayfası ve süzgece uyan toplam not sayısı.

    `q` boşluklardan kelimelere ayrılır; her kelime yalnızca not metninde aranır.
    """
    page_limit, page_offset = validate_pagination(limit, offset)
    text = validate_search(q)
    # NUL karakteri veritabanına sorulamaz; böyle bir metin zaten yoktur.
    if text is not None and "\x00" in text:
        return [], 0
    words = [] if text is None else text.split()
    return article_notes.find_page(session, user.id, words, page_limit, page_offset)


def save(session: Session, user: User, article: Article, body: Any) -> str:
    """Kaydedilen metni döner; commit sonrası satır yeniden okunmaz."""
    text = validate_note_body(body)
    article_notes.save(session, user.id, article.id, text)
    return text


def delete(session: Session, user: User, article: Article) -> None:
    article_notes.remove(session, user.id, article.id)
