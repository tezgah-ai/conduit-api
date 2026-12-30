"""Makale tepkileri."""
from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session

from conduit.core.errors import ApiError
from conduit.models.article import Article
from conduit.models.article_reaction import REACTION_TYPES
from conduit.models.user import User
from conduit.repositories import article_reactions, blocks
from conduit.services.validation import validate_reaction


@dataclass
class Reactions:
    # Dört türün her biri vardır.
    counts: dict[str, int]
    mine: str | None


def view(session: Session, article: Article, viewer: User | None) -> Reactions:
    counts, mine = article_reactions.find(session, article.id, None if viewer is None else viewer.id)
    return Reactions({kind: counts.get(kind, 0) for kind in REACTION_TYPES}, mine)


def _refuse_author(article: Article, user: User) -> None:
    if article.author_id == user.id:
        raise ApiError(403, {"reaction": ["forbidden"]})


def save(session: Session, article: Article, user: User, body: Any) -> Reactions:
    """Sıra: yazarlık, engel, `type`.

    Makale ya da kullanıcı yazma sırasında kalıcı silinirse veritabanı yazmayı reddeder; istek baştan çalışır.
    """
    _refuse_author(article, user)
    if blocks.is_blocking(session, user.id, article.author_id):
        raise ApiError(403, {"reaction": ["blocked"]})
    article_reactions.save(session, user.id, article.id, validate_reaction(body))
    # Commit'ten önce okunur: yeniden okuma başarısız olup istek ikinci kez yazmaz.
    saved = view(session, article, user)
    session.commit()
    return saved


def remove(session: Session, article: Article, user: User) -> Reactions:
    """Tepki yoksa bir şey değişmez. Engel kaldırmayı durdurmaz."""
    _refuse_author(article, user)
    article_reactions.remove(session, user.id, article.id)
    removed = view(session, article, user)
    session.commit()
    return removed
