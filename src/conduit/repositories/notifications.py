from sqlalchemy import ColumnElement, delete, false, func, literal, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, selectinload

from conduit.models.article import Article
from conduit.models.follow import Follow
from conduit.models.notification import Notification
from conduit.models.user import User


def add(
    session: Session,
    recipient_id: int,
    actor_id: int,
    kind: str,
    article_id: int | None = None,
    comment_id: int | None = None,
) -> None:
    """Aynı takip ya da favorinin kaydı varsa bir şey değişmez. Commit etmez: eylemle aynı transaction'dadır."""
    query = insert(Notification).values(
        recipient_id=recipient_id, actor_id=actor_id, type=kind, article_id=article_id, comment_id=comment_id
    )
    session.execute(query.on_conflict_do_nothing())


def add_for_followers(session: Session, article_ids: list[int]) -> None:
    """Her makale için yazarının takipçilerine `article` bildirimi yazar; tek sorgu.

    `created_at` makaleninkidir (yayın anı). Alıcılar transaction sonuna kadar silinemez: hesabı aynı anda
    silinen takipçi beklenir ve atlanır. Commit etmez: yayımlamayla aynı transaction'dadır.
    """
    rows = (
        select(Follow.follower_id, Article.author_id, literal("article"), Article.id, Article.created_at, false())
        .select_from(Article)
        .join(Follow, Follow.followed_id == Article.author_id)
        .join(User, User.id == Follow.follower_id)
        .where(Article.id.in_(article_ids))
        .with_for_update(read=True, key_share=True, of=User)
    )
    columns = ["recipient_id", "actor_id", "type", "article_id", "created_at", "read"]
    session.execute(insert(Notification).from_select(columns, rows).on_conflict_do_nothing())


def remove_follow(session: Session, recipient_id: int, actor_id: int) -> None:
    """Commit etmez."""
    session.execute(
        delete(Notification).where(
            Notification.type == "follow",
            Notification.recipient_id == recipient_id,
            Notification.actor_id == actor_id,
        )
    )


def remove_favorite(session: Session, actor_id: int, article_id: int) -> None:
    """Commit etmez."""
    session.execute(
        delete(Notification).where(
            Notification.type == "favorite",
            Notification.actor_id == actor_id,
            Notification.article_id == article_id,
        )
    )


def of_visible_article() -> ColumnElement[bool]:
    """Silinmiş makalenin bildirimi saklanır ama gösterilmez, sayılmaz ve okunmuş yapılmaz."""
    return ~Notification.article.has(Article.deleted_at.is_not(None))


def find_by_recipient(session: Session, recipient_id: int, limit: int, offset: int) -> list[Notification]:
    """Kullanıcının bildirimlerinin en yeniden eskiye istenen dilimi."""
    query = (
        select(Notification)
        .where(Notification.recipient_id == recipient_id, of_visible_article())
        .options(selectinload(Notification.actor), selectinload(Notification.article))
        .order_by(Notification.created_at.desc(), Notification.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return list(session.scalars(query))


def counts(session: Session, recipient_id: int) -> tuple[int, int]:
    """`(toplam, okunmamış)`; tek sorgu."""
    query = select(func.count(), func.count().filter(Notification.read.is_(False))).where(
        Notification.recipient_id == recipient_id, of_visible_article()
    )
    total, unread = session.execute(query).one()
    return total, unread


def mark_all_read(session: Session, recipient_id: int) -> None:
    session.execute(
        update(Notification)
        .where(Notification.recipient_id == recipient_id, Notification.read.is_(False), of_visible_article())
        .values(read=True)
    )
    session.commit()
