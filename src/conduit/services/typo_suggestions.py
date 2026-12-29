"""Yazım önerileri. Makale çağırandan yayımlanmış olarak gelir."""
from typing import Any

from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import set_committed_value

from conduit.core.errors import ApiError
from conduit.models.article import Article
from conduit.models.typo_suggestion import TypoSuggestion
from conduit.models.user import User
from conduit.repositories import articles, blocks, typo_suggestions, users
from conduit.services import notifications
from conduit.services.validation import validate_typo_answer, validate_typo_suggestion

# `typo_suggestions.id` kolonunun (PostgreSQL integer) alabileceği en büyük değer.
MAX_ID = 2**31 - 1


def _not_found() -> ApiError:
    return ApiError(404, {"suggestion": ["not found"]})


def _lock_article(session: Session, article_id: int) -> None:
    """Makale bu arada silindiyse 404.

    Kilit sırası hesap silmedeki gibidir (önce makale, sonra kullanıcı, sonra ona bağlı kayıtlar): deadlock olmaz.
    """
    if not articles.lock_reference(session, article_id):
        raise ApiError(404, {"article": ["not found"]})


def _check_author(article: Article, user: User) -> None:
    if article.author_id != user.id:
        raise ApiError(403, {"suggestion": ["forbidden"]})


def create(session: Session, article: Article, sender: User, body: Any) -> TypoSuggestion:
    """Sıra: gönderen makalenin yazarıysa 403, yazar göndereni engellediyse 403, alanlar, tekrar."""
    if article.author_id == sender.id:
        raise ApiError(403, {"suggestion": ["forbidden"]})
    if blocks.is_blocking(session, article.author_id, sender.id):
        raise ApiError(403, {"suggestion": ["blocked"]})
    original, correction = validate_typo_suggestion(body)
    _lock_article(session, article.id)
    if not users.lock_reference(session, sender.id):
        raise ApiError(401, {"token": ["is invalid"]})
    suggestion = typo_suggestions.add(session, article.id, sender.id, original, correction)
    if suggestion is None:
        raise ApiError(422, {"suggestion": ["already exists"]})
    set_committed_value(suggestion, "sender", sender)
    notifications.suggested(session, article, suggestion)
    # Commit sonrası yeniden okuma yapılmaz: o arada silinen öneri için istek baştan çalışırdı.
    session.expire_on_commit = False
    session.commit()
    return suggestion


def list_for(session: Session, article: Article, user: User) -> list[TypoSuggestion]:
    """Kullanıcı makalenin yazarı değilse 403."""
    _check_author(article, user)
    return typo_suggestions.find_by_article(session, article.id)


def answer(session: Session, article: Article, user: User, suggestion_id: str, body: Any) -> TypoSuggestion:
    """Sıra: kullanıcı yazar değilse 403, öneri bu makalede yoksa 404, `status` geçersizse 422.

    Cevap kesindir: aynı cevabın tekrarı bir şey değiştirmez, farklı cevap 422 alır.
    """
    _check_author(article, user)
    # Çok uzun string `int()` sınırını aşar; önce uzunluğa bakılır.
    valid = suggestion_id.isascii() and suggestion_id.isdigit() and len(suggestion_id) <= len(str(MAX_ID))
    number = int(suggestion_id) if valid else None
    suggestion = None if number is None or number > MAX_ID else typo_suggestions.get(session, number)
    if suggestion is None or suggestion.article_id != article.id:
        raise _not_found()
    status = validate_typo_answer(body)
    _lock_article(session, article.id)
    if not users.lock_reference(session, suggestion.sender_id):
        raise _not_found()
    if typo_suggestions.answer(session, suggestion.id, status):
        notifications.suggestion_answered(session, article, suggestion, status)
        session.expire_on_commit = False
        session.commit()
    else:
        current = typo_suggestions.status_of(session, suggestion.id)
        if current is None:
            raise _not_found()
        if current != status:
            raise ApiError(422, {"suggestion": ["already answered"]})
    set_committed_value(suggestion, "status", status)
    return suggestion
