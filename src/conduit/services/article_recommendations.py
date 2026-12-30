"""Yazıyı takipçiye önerme. Makale çağırandan yayımlanmış olarak gelir."""
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import Row
from sqlalchemy.orm import Session

from conduit.core.errors import ApiError
from conduit.models.article import Article
from conduit.models.article_recommendation import ArticleRecommendation
from conduit.models.user import User
from conduit.repositories import article_recommendations, articles, blocks, follows, users
from conduit.services import notifications
from conduit.services.validation import validate_recommendation

# `LIMIT_WINDOW` içinde bir gönderenin en fazla öneri sayısı.
DAILY_LIMIT = 10
LIMIT_WINDOW = timedelta(hours=24)


def _not_a_follower() -> ApiError:
    return ApiError(422, {"recipient": ["not a follower"]})


def send(session: Session, article: Article, sender: User, body: Any) -> tuple[ArticleRecommendation, str]:
    """Öneriyi ve alıcının adını döner. Sıra: alanlar, takipçi, bir kez kuralı, günlük sınır.

    İki kullanıcı transaction sonuna kadar kilitlidir: gönderenin aynı anda gelen istekleri sıraya girer,
    engelleme ve hesap silme beklenir ya da bekletilir.
    """
    username, note = validate_recommendation(body)
    recipient = None if username is None else users.get_by_username(session, username)
    if recipient is None or recipient.id == sender.id:
        raise _not_a_follower()
    # Kilit sırası hesap silmedeki gibidir (önce makale, sonra kullanıcı): deadlock olmaz.
    if not articles.lock_reference(session, article.id):
        raise ApiError(404, {"article": ["not found"]})
    users.lock_pair(session, sender.id, recipient.id)
    if not users.exists(session, sender.id):
        raise ApiError(401, {"token": ["is invalid"]})
    # Kilitten sonra okunur: silinen alıcının takip kaydı da yoktur.
    follower = follows.followed_among(session, recipient.id, {sender.id})
    if not follower or blocks.exists_between(session, sender.id, recipient.id):
        raise _not_a_follower()
    if article_recommendations.was_sent(session, sender.id, recipient.id, article.id):
        raise ApiError(422, {"recommendation": ["already sent"]})
    since = datetime.now(UTC) - LIMIT_WINDOW
    if article_recommendations.count_since(session, sender.id, since) >= DAILY_LIMIT:
        raise ApiError(422, {"recommendation": ["daily limit reached"]})
    recommendation = article_recommendations.add(session, sender.id, recipient.id, article.id, note)
    notifications.recommended(session, recommendation)
    article_recommendations.save(session)
    return recommendation, recipient.username


def followers(session: Session, article: Article, user: User) -> list[Row[tuple[str, str | None, bool]]]:
    """`user`ın takipçileri ve her birine bu makalenin önerilip önerilmediği."""
    return article_recommendations.followers(session, user.id, article.id)
