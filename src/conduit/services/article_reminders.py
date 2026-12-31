from datetime import datetime
from typing import Any

from sqlalchemy import Row
from sqlalchemy.orm import Session

from conduit.models.article import Article
from conduit.models.user import User
from conduit.repositories import article_reminders, articles
from conduit.services.validation import validate_pagination, validate_reminder


def save(session: Session, user: User, article: Article, body: Any) -> datetime:
    """Hatırlatmayı kurar ya da yenisiyle değiştirir ve zamanını döner."""
    remind_at = validate_reminder(body)
    article_reminders.save(session, user.id, article.id, remind_at)
    return remind_at


def get(session: Session, user: User, article: Article) -> datetime | None:
    return article_reminders.get(session, user.id, article.id)


def remove(session: Session, user: User, article: Article) -> None:
    """Tekrarlanabilir; kayıt yoksa bir şey değişmez."""
    article_reminders.remove(session, user.id, article.id)


def page(
    session: Session, user: User, limit: str | None, offset: str | None
) -> tuple[list[Row[tuple[datetime, str, str]]], int]:
    """Bekleyen hatırlatmaların istenen sayfası ve toplam sayı."""
    page_limit, page_offset = validate_pagination(limit, offset)
    articles.publish_due(session)
    found = article_reminders.find_by_user(session, user.id, page_limit, page_offset)
    return found, article_reminders.count_by_user(session, user.id)
