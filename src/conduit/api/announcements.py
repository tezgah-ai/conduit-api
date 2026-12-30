"""Duyuru adresleri."""
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, Header, Response, status
from sqlalchemy.orm import Session

from conduit.api.formats import timestamp
from conduit.core.database import get_session
from conduit.core.retry import RetryOnDeletedRoute
from conduit.services import announcements, users

router = APIRouter(route_class=RetryOnDeletedRoute)


def _announcement_response(announcement: announcements.AnnouncementView | None) -> dict[str, Any]:
    if announcement is None:
        return {"announcement": None}
    return {
        "announcement": {
            "id": announcement.id,
            "body": announcement.body,
            "createdAt": timestamp(announcement.created_at),
        }
    }


@router.post("/announcements", status_code=status.HTTP_201_CREATED)
def publish_announcement(
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
    body: Annotated[Any, Body()] = None,
) -> dict[str, Any]:
    user = users.authenticate(session, authorization)
    return _announcement_response(announcements.publish(session, user, body))


# Oturum istemez; geçerli token yalnızca engel kontrolünde kullanılır.
@router.get("/announcements/latest")
def read_latest_announcement(
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
    author: str = "",
) -> dict[str, Any]:
    viewer = users.identify(session, authorization)
    return _announcement_response(announcements.latest(session, users.get_by_username(session, author), viewer))


# `id` metin olarak alınır: sayı olmayan değer de `{"errors": ...}` biçiminde 404 döner.
@router.delete("/announcements/{announcement_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_announcement(
    announcement_id: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> Response:
    user = users.authenticate(session, authorization)
    announcements.delete(session, user, announcement_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
