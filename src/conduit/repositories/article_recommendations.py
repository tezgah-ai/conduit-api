from datetime import datetime

from sqlalchemy import Row, exists, func, select
from sqlalchemy.orm import Session

from conduit.models.article import Article
from conduit.models.article_recommendation import ArticleRecommendation, ArticleRecommendationSend
from conduit.models.follow import Follow
from conduit.models.user import User


def add(
    session: Session, sender_id: int, recipient_id: int, article_id: int, note: str | None
) -> ArticleRecommendation:
    """Öneriyi ve sayım kaydını ekler. Commit etmez: bildirim aynı transaction'da yazılır."""
    recommendation = ArticleRecommendation(
        sender_id=sender_id, recipient_id=recipient_id, article_id=article_id, note=note
    )
    session.add(recommendation)
    session.flush()
    session.add(ArticleRecommendationSend(sender_id=sender_id, created_at=recommendation.created_at))
    return recommendation


def save(session: Session) -> None:
    """Commit sonrası nesne yeniden okunmaz: okuma başarısız olursa istek baştan çalışıp ikinci kez yazardı."""
    session.expire_on_commit = False
    session.commit()


def was_sent(session: Session, sender_id: int, recipient_id: int, article_id: int) -> bool:
    query = select(
        exists().where(
            ArticleRecommendation.sender_id == sender_id,
            ArticleRecommendation.recipient_id == recipient_id,
            ArticleRecommendation.article_id == article_id,
        )
    )
    return session.scalars(query).one()


def count_since(session: Session, sender_id: int, since: datetime) -> int:
    """`sender_id` kullanıcısının `since` anından sonra kabul edilen öneri sayısı; silinen öneriler dahildir."""
    query = (
        select(func.count())
        .select_from(ArticleRecommendationSend)
        .where(ArticleRecommendationSend.sender_id == sender_id, ArticleRecommendationSend.created_at > since)
    )
    return session.scalars(query).one()


def followers(session: Session, sender_id: int, article_id: int) -> list[Row[tuple[str, str | None, bool]]]:
    """Takipçilerin `(username, image, recommended)` değerleri, username sırasıyla; tek sorgu."""
    recommended = exists().where(
        ArticleRecommendation.sender_id == sender_id,
        ArticleRecommendation.recipient_id == User.id,
        ArticleRecommendation.article_id == article_id,
    )
    query = (
        select(User.username, User.image, recommended.label("recommended"))
        .join(Follow, Follow.follower_id == User.id)
        .where(Follow.followed_id == sender_id, Follow.follower_id != sender_id)
        .order_by(User.username)
    )
    return list(session.execute(query))


def sent_by(session: Session, sender_id: int) -> list[Row[tuple[ArticleRecommendation, str, str, str]]]:
    """Silinmemiş makalelerdeki öneriler, alıcının adı ve makalenin `slug`, `title` değerleri, eskiden yeniye."""
    query = (
        select(ArticleRecommendation, User.username, Article.slug, Article.title)
        .join(User, User.id == ArticleRecommendation.recipient_id)
        .join(Article, Article.id == ArticleRecommendation.article_id)
        .where(ArticleRecommendation.sender_id == sender_id, Article.deleted_at.is_(None))
        .order_by(ArticleRecommendation.created_at, ArticleRecommendation.id)
    )
    return list(session.execute(query))
