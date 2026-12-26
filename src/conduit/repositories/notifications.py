from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, selectinload

from conduit.models.notification import Notification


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


def find_by_recipient(session: Session, recipient_id: int, limit: int, offset: int) -> list[Notification]:
    """Kullanıcının bildirimlerinin en yeniden eskiye istenen dilimi."""
    query = (
        select(Notification)
        .where(Notification.recipient_id == recipient_id)
        .options(selectinload(Notification.actor), selectinload(Notification.article))
        .order_by(Notification.created_at.desc(), Notification.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return list(session.scalars(query))


def counts(session: Session, recipient_id: int) -> tuple[int, int]:
    """`(toplam, okunmamış)`; tek sorgu."""
    query = select(func.count(), func.count().filter(Notification.read.is_(False))).where(
        Notification.recipient_id == recipient_id
    )
    total, unread = session.execute(query).one()
    return total, unread


def mark_all_read(session: Session, recipient_id: int) -> None:
    session.execute(
        update(Notification)
        .where(Notification.recipient_id == recipient_id, Notification.read.is_(False))
        .values(read=True)
    )
    session.commit()
