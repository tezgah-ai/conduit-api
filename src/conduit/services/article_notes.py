"""Kullanıcının makaleye yazdığı kişisel not. Küfür filtresinden geçmez, bildirim üretmez."""
from typing import Any

from sqlalchemy.orm import Session

from conduit.models.article import Article
from conduit.models.user import User
from conduit.repositories import article_notes
from conduit.services.validation import validate_note_body


def get(session: Session, user: User, article: Article) -> str | None:
    """`user`ın notunun metni; notu yoksa `None`."""
    return article_notes.find_body(session, user.id, article.id)


def save(session: Session, user: User, article: Article, body: Any) -> str:
    """Kaydedilen metni döner; commit sonrası satır yeniden okunmaz."""
    text = validate_note_body(body)
    article_notes.save(session, user.id, article.id, text)
    return text


def delete(session: Session, user: User, article: Article) -> None:
    article_notes.remove(session, user.id, article.id)
