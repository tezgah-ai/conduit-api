"""Takipçilere duyurular."""
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy.orm import Session

from conduit.core.errors import ApiError
from conduit.models.announcement import Announcement
from conduit.models.user import User
from conduit.repositories import announcements, blocks, users
from conduit.services import notifications
from conduit.services.validation import parse_id, validate_announcement_body

# Bir kullanıcının iki duyurusu arasında geçmesi gereken süre.
INTERVAL = timedelta(hours=24)


@dataclass
class AnnouncementView:
    id: int
    body: str
    created_at: datetime


def _view(announcement: Announcement) -> AnnouncementView:
    return AnnouncementView(announcement.id, announcement.body, announcement.created_at)


def publish(session: Session, author: User, body: Any) -> AnnouncementView:
    """Duyuruyu ve takipçi bildirimlerini tek transaction'da yazar."""
    text = validate_announcement_body(body)
    author_id = author.id
    # Aynı kullanıcının eşzamanlı istekleri sıraya girer: ikincisi ilkinin duyurusunu görür.
    users.lock(session, author_id)
    if announcements.published_after(session, author_id, datetime.now(UTC) - INTERVAL):
        raise ApiError(422, {"announcement": ["daily limit reached"]})
    announcement = announcements.add(session, author_id, text)
    notifications.announced(session, announcement)
    # Commit'ten önce okunur: yeniden okuma başarısız olup istek ikinci kez yazmaz.
    published = _view(announcement)
    session.commit()
    return published


def latest(session: Session, author: User, viewer: User | None) -> AnnouncementView | None:
    """Yazarın son duyurusu; yoksa, silinmişse ya da yazar `viewer`ı engelliyorsa `None`."""
    if viewer is not None and blocks.is_blocking(session, author.id, viewer.id):
        return None
    announcement = announcements.latest(session, author.id)
    if announcement is None or announcement.body is None:
        return None
    return _view(announcement)


def delete(session: Session, user: User, announcement_id: str) -> None:
    """Metni ve bildirimleri siler; yayın zamanı günlük sınır için kalır."""
    number = parse_id(announcement_id)
    announcement = None if number is None else announcements.lock(session, number)
    if announcement is None:
        raise ApiError(404, {"announcement": ["not found"]})
    if announcement.author_id != user.id:
        raise ApiError(403, {"announcement": ["forbidden"]})
    announcement.body = None
    notifications.announcement_deleted(session, announcement)
    session.commit()
