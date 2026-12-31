"""Kullanıcının kendi verilerini dışa aktarması."""
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import Row
from sqlalchemy.orm import Session

from conduit.core.errors import ApiError
from conduit.models.announcement import Announcement
from conduit.models.article import Article
from conduit.models.article_recommendation import ArticleRecommendation
from conduit.models.article_version import ArticleVersion
from conduit.models.comment import Comment
from conduit.models.notification import Notification
from conduit.models.question import Question
from conduit.models.typo_suggestion import TypoSuggestion
from conduit.models.user import User
from conduit.repositories import (
    announcements,
    article_recommendations,
    article_versions,
    articles,
    exports,
<<<<<<< HEAD
    questions,
=======
    follow_groups,
>>>>>>> origin/main
    reading_history,
    saved_searches,
    users,
)
from conduit.repositories.follow_groups import Group


@dataclass
class Export:
    """Kullanıcıyla ilgili tutulan kayıtlar; alanların biçimi `repositories.exports` fonksiyonlarındaki gibidir."""

    username: str
    email: str
    bio: str | None
    image: str | None
    links: list[dict[str, str]]
    hide_covers: bool
    keep_reading_history: bool
    weekly_reading_goal: int | None
    notification_preferences: dict[str, bool]
    articles: list[Article]
    # Makale `id`si başına eski sürümler, en yeni önce; sürümü olmayan makale yoktur.
    versions: dict[int, list[ArticleVersion]]
    comments: list[Row[tuple[Comment, str, str]]]
    liked_comments: list[Row[tuple[int, str, str]]]
    comment_reports: list[Row[tuple[int, str, str, str]]]
    favorites: list[Row[tuple[str, str]]]
    # `(type, slug, title)`.
    reactions: list[Row[tuple[str, str, str]]]
    following: list[str]
    followers: list[str]
    # Yazar grupları, ilk açılan önce.
    follow_groups: list[Group]
    followed_tags: list[str]
    muted_tags: list[str]
    muted_authors: list[str]
    blocked_users: list[str]
    notifications: list[Row[tuple[Notification, str, str | None, str | None]]]
    read_articles: list[Row[tuple[str, str]]]
    # `(slug, title, username, read_at, content_warning)`, son okunan önce.
    reading_history: list[Row[tuple[str, str, str, datetime, str | None]]]
    read_later_articles: list[Row[tuple[str, str]]]
    pinned_article: Row[tuple[str, str]] | None
    reading_progress: list[Row[tuple[str, str, int]]]
    # Listenin adı ve yazılarının `(slug, title)` değerleri.
    lists: list[tuple[str, list[tuple[str, str]]]]
    # Kayıtlı aramalar, ilk kaydedilen önce.
    saved_searches: list[Row]
    article_notes: list[Row[tuple[str, str, str]]]
    highlights: list[Row[tuple[str, str, str]]]
    # Makale `id`si başına anketin sorusu ve seçenekleri; anketsiz makale yoktur.
    polls: dict[int, tuple[str, list[str]]]
    poll_votes: list[Row[tuple[str, str, str, str]]]
    typo_suggestions: list[Row[tuple[TypoSuggestion, str, str]]]
    announcements: list[Announcement]
    # `(öneri, alıcının adı, slug, title)`, eskiden yeniye.
    recommendations: list[Row[tuple[ArticleRecommendation, str, str, str]]]
    # `(karşı tarafın adı, soru)`, eskiden yeniye.
    asked_questions: list[Row[tuple[str, Question]]]
    received_questions: list[Row[tuple[str, Question]]]


def collect(session: Session, user: User) -> Export:
    """Yalnızca `user`ın kayıtları. Bildirimleri okunmuş yapmaz, okuma saymaz.

    Hesap okuma sırasında silinirse 401: yarım veri dönmez.
    """
    # Zamanı gelen taslaklar öteki makale okumalarındaki gibi yayımlanmış görünür.
    articles.publish_due(session)
    user_id = user.id
    versions: dict[int, list[ArticleVersion]] = {}
    for version in article_versions.find_by_author(session, user_id):
        versions.setdefault(version.article_id, []).append(version)
    export = Export(
        username=user.username,
        email=user.email,
        bio=user.bio,
        image=user.image,
        links=user.links,
        hide_covers=user.hide_covers,
        keep_reading_history=user.keep_reading_history,
        weekly_reading_goal=user.weekly_reading_goal,
        notification_preferences=user.notification_preferences,
        articles=exports.articles(session, user_id),
        versions=versions,
        comments=exports.comments(session, user_id),
        liked_comments=exports.liked_comments(session, user_id),
        comment_reports=exports.comment_reports(session, user_id),
        favorites=exports.favorites(session, user_id),
        reactions=exports.reactions(session, user_id),
        following=exports.following(session, user_id),
        followers=exports.followers(session, user_id),
        follow_groups=follow_groups.find(session, user_id),
        followed_tags=exports.followed_tags(session, user_id),
        muted_tags=exports.muted_tags(session, user_id),
        muted_authors=exports.muted_authors(session, user_id),
        blocked_users=exports.blocked_users(session, user_id),
        notifications=exports.notifications(session, user_id),
        read_articles=exports.read_articles(session, user_id),
        reading_history=reading_history.find(session, user_id),
        read_later_articles=exports.read_later_articles(session, user_id),
        pinned_article=exports.pinned_article(session, user_id),
        reading_progress=exports.reading_progress(session, user_id),
        lists=exports.reading_lists(session, user_id),
        saved_searches=saved_searches.find(session, user_id),
        article_notes=exports.article_notes(session, user_id),
        highlights=exports.highlights(session, user_id),
        polls=exports.polls(session, user_id),
        poll_votes=exports.poll_votes(session, user_id),
        typo_suggestions=exports.typo_suggestions(session, user_id),
        announcements=announcements.find_by_author(session, user_id),
        recommendations=article_recommendations.sent_by(session, user_id),
        asked_questions=questions.asked_by(session, user_id),
        received_questions=questions.received_by(session, user_id),
    )
    # Bütün okumalardan sonra: hesap silme tek transaction'dır, hesap hâlâ varsa okumalar eksiksizdir.
    if not users.exists(session, user_id):
        raise ApiError(401, {"token": ["is invalid"]})
    return export
