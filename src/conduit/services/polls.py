"""Makale anketleri ve oylar."""
from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session

from conduit.core.errors import ApiError
from conduit.models.article import Article
from conduit.models.user import User
from conduit.repositories import polls
from conduit.services.validation import validate_poll, validate_poll_vote


@dataclass
class Option:
    id: int
    text: str
    # Sonuçları göremeyen için `None`.
    percent: int | None


@dataclass
class PollView:
    """Anketin bir kullanıcıya görünen hali; sonuçları göremeyen için sayılar `None`dır."""

    question: str
    options: list[Option]
    total_votes: int | None
    voted_option_id: int | None


def _percent(votes: int, total: int) -> int:
    """En yakın tam sayıya, yarım yukarı yuvarlanmış yüzde; oy yoksa 0."""
    return (200 * votes + total) // (2 * total) if total else 0


def view(session: Session, article: Article, viewer: User | None) -> PollView | None:
    """Makalenin anketi; yoksa `None`. Sonuçları yalnızca oy veren ve makalenin yazarı görür."""
    viewer_id = None if viewer is None else viewer.id
    rows = polls.find(session, article.id, viewer_id)
    if not rows:
        return None
    voted = next((option_id for _, _, option_id, _, _, own in rows if own), None)
    visible = voted is not None or viewer_id == article.author_id
    total = sum(votes for *_, votes, _ in rows)
    options = [
        Option(option_id, text, _percent(votes, total) if visible else None)
        for _, _, option_id, text, votes, _ in rows
    ]
    return PollView(rows[0][1], options, total if visible else None, voted)


def _article_not_found() -> ApiError:
    return ApiError(404, {"article": ["not found"]})


def _lock_editable(session: Session, article: Article) -> None:
    """Makaleyi kilitler; bu arada silindiyse 404, ankete oy verilmişse 403."""
    if not polls.lock_article(session, article.id):
        raise _article_not_found()
    if polls.has_votes(session, article.id):
        raise ApiError(403, {"poll": ["has votes"]})


def save(session: Session, article: Article, author: User, body: Any) -> PollView:
    """Anketi ekler ya da yenisiyle değiştirir. Yazarlık önceden denetlenir."""
    _lock_editable(session, article)
    question, options = validate_poll(body)
    polls.remove(session, article.id)
    polls.add(session, article.id, question, options)
    # Commit'ten önce okunur: yeniden okuma başarısız olup istek ikinci kez yazmaz.
    saved = view(session, article, author)
    session.commit()
    return saved


def remove(session: Session, article: Article) -> None:
    """Anket yoksa bir şey değişmez. Yazarlık önceden denetlenir."""
    _lock_editable(session, article)
    polls.remove(session, article.id)
    session.commit()


def vote(session: Session, article: Article, user: User, body: Any) -> PollView:
    """Sıra: anket yoksa 404, daha önce oy verilmişse 403, sonra `optionId`.

    Kullanıcı yazma sırasında silinirse veritabanı yazmayı reddeder; istek baştan çalışıp 401 döner.
    """
    if not polls.lock_article(session, article.id):
        raise _article_not_found()
    rows = polls.find(session, article.id, user.id)
    if not rows:
        raise ApiError(404, {"poll": ["not found"]})
    if any(own for *_, own in rows):
        raise ApiError(403, {"poll": ["already voted"]})
    option_id = validate_poll_vote(body, {row[2] for row in rows})
    polls.add_vote(session, rows[0][0], user.id, option_id)
    # Commit'ten önce okunur: yeniden okuma başarısız olup istek ikinci kez oy yazmaz.
    voted = view(session, article, user)
    session.commit()
    return voted
