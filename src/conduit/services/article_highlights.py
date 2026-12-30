"""Kullanıcının makaleden sakladığı cümleler. Küfür filtresinden geçmez, bildirim üretmez."""
from typing import Any

from sqlalchemy.orm import Session

from conduit.core.errors import ApiError
from conduit.models.article import Article
from conduit.models.article_highlight import ArticleHighlight
from conduit.models.user import User
from conduit.repositories import article_highlights, articles, users
from conduit.services.validation import parse_id, validate_highlight

# Bir kullanıcının bir makalede saklayabileceği en fazla cümle.
MAX_HIGHLIGHTS = 100


def find_own(session: Session, user: User, article: Article) -> list[ArticleHighlight]:
    return article_highlights.find_all(session, user.id, article.id)


def save(session: Session, user: User, article: Article, body: Any) -> tuple[ArticleHighlight, bool]:
    """Cümle ve yeni kaydedilip kaydedilmediği. Aynı `text` ve `occurrence` varsa var olan kayıt döner."""
    text, occurrence = validate_highlight(body)
    user_id, article_id = user.id, article.id
    # Kilit sırası hesap silmedeki gibidir (önce makale, sonra kullanıcı); ters sıra deadlock üretir.
    if not articles.lock_reference(session, article_id):
        raise ApiError(404, {"article": ["not found"]})
    # Kullanıcının aynı anda gelen istekleri sıraya girer: tekrar ve sınır kontrolü güncel kayıtları görür.
    users.lock(session, user_id)
    existing = article_highlights.find_same(session, user_id, article_id, text, occurrence)
    if existing is not None:
        return existing, False
    if article_highlights.count(session, user_id, article_id) >= MAX_HIGHLIGHTS:
        raise ApiError(422, {"highlights": ["limit reached"]})
    highlight = ArticleHighlight(user_id=user_id, article_id=article_id, text=text, occurrence=occurrence)
    article_highlights.add(session, highlight)
    return highlight, True


def delete(session: Session, user: User, article: Article, highlight_id: str) -> None:
    number = parse_id(highlight_id)
    if number is not None:
        article_highlights.remove(session, user.id, article.id, number)
