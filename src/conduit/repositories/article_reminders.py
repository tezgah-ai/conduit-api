from datetime import datetime

from sqlalchemy import ColumnElement, Row, Select, delete, func, select, tuple_
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from conduit.models.article import Article
from conduit.models.article_reminder import ArticleReminder
from conduit.models.user import User
from conduit.repositories import notifications


def save(session: Session, user_id: int, article_id: int, remind_at: datetime) -> None:
    """Varsa eskisinin yerine geçer (aynı anda gelen istek dahil); tek ifadedir."""
    query = insert(ArticleReminder).values(user_id=user_id, article_id=article_id, remind_at=remind_at)
    session.execute(
        query.on_conflict_do_update(
            index_elements=[ArticleReminder.user_id, ArticleReminder.article_id],
            set_={"remind_at": query.excluded.remind_at},
        )
    )
    session.commit()


def remove(session: Session, user_id: int, article_id: int) -> None:
    """Kayıt yoksa bir şey değişmez."""
    session.execute(
        delete(ArticleReminder).where(ArticleReminder.user_id == user_id, ArticleReminder.article_id == article_id)
    )
    session.commit()


def get(session: Session, user_id: int, article_id: int) -> datetime | None:
    query = select(ArticleReminder.remind_at).where(
        ArticleReminder.user_id == user_id, ArticleReminder.article_id == article_id
    )
    return session.scalars(query).one_or_none()


def _pending(user_id: int) -> Select[tuple[datetime, str, str]]:
    """Silinmemiş makalelerin hatırlatmaları, `(remind_at, slug, title)`."""
    return (
        select(ArticleReminder.remind_at, Article.slug, Article.title)
        .join(Article, Article.id == ArticleReminder.article_id)
        .where(ArticleReminder.user_id == user_id, Article.deleted_at.is_(None))
    )


def find_by_user(
    session: Session, user_id: int, limit: int | None = None, offset: int = 0
) -> list[Row[tuple[datetime, str, str]]]:
    """En yakın zamandan uzağa; `limit` `None` ise hepsi döner."""
    query = _pending(user_id).order_by(ArticleReminder.remind_at, Article.id).limit(limit).offset(offset)
    return list(session.execute(query))


def count_by_user(session: Session, user_id: int) -> int:
    return session.scalar(select(func.count()).select_from(_pending(user_id).subquery()))


def deliver_due(session: Session, now: datetime, condition: ColumnElement[bool]) -> bool:
    """`condition`a uyan makalelerin zamanı gelen hatırlatmalarını bildirime çevirir; çevrilen varsa `True`.

    Kayıt tek ifadede silinir: aynı anda gelen okumalardan yalnızca biri satırı alır. Makale ve alıcı, kayıttan
    önce kilitlenir (kalıcı silmelerle aynı sıra). Commit etmez: silme ve bildirim aynı transaction'dadır.
    """
    due = (
        select(ArticleReminder.user_id, ArticleReminder.article_id)
        .join(Article, Article.id == ArticleReminder.article_id)
        .join(User, User.id == ArticleReminder.user_id)
        .where(ArticleReminder.remind_at <= now, condition)
        .with_for_update(read=True, key_share=True, of=[Article, User])
        .correlate(None)
    )
    query = (
        delete(ArticleReminder)
        # Dıştaki zaman koşulu, arada ertelenen kaydı korur.
        .where(tuple_(ArticleReminder.user_id, ArticleReminder.article_id).in_(due), ArticleReminder.remind_at <= now)
        .returning(ArticleReminder.user_id, ArticleReminder.article_id, ArticleReminder.remind_at)
        .execution_options(synchronize_session=False)
    )
    delivered = session.execute(query).all()
    if delivered:
        notifications.add_for_reminders(session, delivered)
    return bool(delivered)


def remove_due(session: Session, now: datetime, article_ids: Select[tuple[int]]) -> None:
    """Makalelerin zamanı geçmiş hatırlatmalarını bildirmeden siler. Commit etmez."""
    query = delete(ArticleReminder).where(
        ArticleReminder.article_id.in_(article_ids), ArticleReminder.remind_at <= now
    )
    session.execute(query.execution_options(synchronize_session=False))
