from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header
from sqlalchemy.orm import Session

from conduit.api.formats import timestamp
from conduit.core.database import get_session
from conduit.core.retry import RetryOnDeletedRoute
from conduit.models.notification import Notification
from conduit.models.typo_suggestion import ANSWERS
from conduit.services import notifications, users

router = APIRouter(route_class=RetryOnDeletedRoute)
# Önerilen metni de taşıyan bildirim türleri.
ANSWER_TYPES = tuple(f"suggestion_{answer}" for answer in ANSWERS)


def _notification(notification: Notification) -> dict[str, Any]:
    actor, article = notification.actor, notification.article
    body = {
        "id": notification.id,
        "type": notification.type,
        "actor": {"username": actor.username, "image": actor.image},
        "article": None if article is None else {"slug": article.slug, "title": article.title},
        "createdAt": timestamp(notification.created_at),
        "read": notification.read,
    }
    if notification.type in ANSWER_TYPES:
        body["suggestion"] = {"original": notification.suggestion.original}
    if notification.type == "announcement":
        body["announcement"] = {"body": notification.announcement.body}
    if notification.type == "recommendation":
        body["recommendation"] = {"note": notification.recommendation.note}
    return body


@router.get("/notifications")
def list_notifications(
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
    # Metin olarak alınır: hatalı değer `{"errors": ...}` biçiminde 422 döner.
    limit: str | None = None,
    offset: str | None = None,
) -> dict[str, Any]:
    # Kimlik kontrolü parametre doğrulamasından önce yapılır.
    user = users.authenticate(session, authorization)
    found, total, unread = notifications.page(session, user, limit, offset)
    return {
        "notifications": [_notification(item) for item in found],
        "notificationsCount": total,
        "unreadCount": unread,
    }


@router.post("/notifications/read")
def read_notifications(
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, int]:
    user = users.authenticate(session, authorization)
    notifications.mark_all_read(session, user)
    return {"unreadCount": 0}
