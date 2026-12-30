from datetime import datetime

from sqlalchemy import exists, select
from sqlalchemy.orm import Session

from conduit.models.announcement import Announcement


def add(session: Session, author_id: int, body: str) -> Announcement:
    """Commit etmez: bildirimler aynı transaction'da yazılır."""
    announcement = Announcement(author_id=author_id, body=body)
    session.add(announcement)
    session.flush()
    return announcement


def published_after(session: Session, author_id: int, moment: datetime) -> bool:
    """Yazarın `moment`ten sonra yayımladığı duyuru var mı? Silinenler de sayılır."""
    query = select(exists().where(Announcement.author_id == author_id, Announcement.created_at > moment))
    return session.scalars(query).one()


def latest(session: Session, author_id: int) -> Announcement | None:
    """Yazarın en son yayımladığı duyuru; silinmiş olabilir."""
    query = (
        select(Announcement)
        .where(Announcement.author_id == author_id)
        .order_by(Announcement.created_at.desc(), Announcement.id.desc())
        .limit(1)
    )
    return session.scalars(query).one_or_none()


def lock(session: Session, announcement_id: int) -> Announcement | None:
    """Silinmemiş duyuru; transaction sonuna kadar kilitlenir."""
    query = (
        select(Announcement)
        .where(Announcement.id == announcement_id, Announcement.body.is_not(None))
        .with_for_update(key_share=True)
    )
    return session.scalars(query).one_or_none()


def find_by_author(session: Session, author_id: int) -> list[Announcement]:
    """Yazarın silinmemiş duyuruları, en yeni başta."""
    query = (
        select(Announcement)
        .where(Announcement.author_id == author_id, Announcement.body.is_not(None))
        .order_by(Announcement.created_at.desc(), Announcement.id.desc())
    )
    return list(session.scalars(query))
