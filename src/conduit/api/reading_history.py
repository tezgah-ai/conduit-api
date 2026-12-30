"""Okuma geçmişi: yalnızca isteği yapanın kayıtları."""
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, Header, Response, status
from sqlalchemy.orm import Session

from conduit.api.formats import timestamp
from conduit.core.clock import get_now
from conduit.core.database import get_session
from conduit.core.retry import RetryOnDeletedRoute
from conduit.services import reading_history, reading_summary, users

router = APIRouter(route_class=RetryOnDeletedRoute)


@router.get("/user/history")
def list_history(
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
    limit: str | None = None,
    offset: str | None = None,
) -> dict[str, Any]:
    # Kimlik kontrolü parametre doğrulamasından önce yapılır.
    user = users.authenticate(session, authorization)
    enabled = user.keep_reading_history
    found, total = reading_history.find_page(session, user, limit, offset)
    history = [
        {
            "article": {
                "slug": row.slug,
                "title": row.title,
                "author": {"username": row.username},
                "contentWarning": row.content_warning,
            },
            "readAt": timestamp(row.read_at),
        }
        for row in found
    ]
    return {"history": history, "historyCount": total, "enabled": enabled}


@router.get("/user/reading-summary")
def get_reading_summary(
    session: Annotated[Session, Depends(get_session)],
    now: Annotated[datetime, Depends(get_now)],
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, Any]:
    user = users.authenticate(session, authorization)
    enabled = user.keep_reading_history
    return {"weeks": reading_summary.weekly(session, user, now), "enabled": enabled}


@router.put("/user/history")
def update_history_setting(
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
    body: Annotated[Any, Body()] = None,
) -> dict[str, bool]:
    # Kimlik kontrolü alan doğrulamasından önce yapılır.
    user = users.authenticate(session, authorization)
    return {"enabled": reading_history.set_keep(session, user, body)}


@router.delete("/user/history", status_code=status.HTTP_204_NO_CONTENT)
def clear_history(
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> Response:
    user = users.authenticate(session, authorization)
    reading_history.remove_all(session, user)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/user/history/{slug}", status_code=status.HTTP_204_NO_CONTENT)
def remove_from_history(
    slug: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> Response:
    user = users.authenticate(session, authorization)
    reading_history.remove(session, user, slug)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
