"""Haftalık okuma hedefi: yalnızca isteği yapanın hedefi."""
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, Header, Response, status
from sqlalchemy.orm import Session

from conduit.core.clock import get_now
from conduit.core.database import get_session
from conduit.core.retry import RetryOnDeletedRoute
from conduit.services import reading_goal, users

router = APIRouter(route_class=RetryOnDeletedRoute)


@router.get("/user/reading-goal")
def get_reading_goal(
    session: Annotated[Session, Depends(get_session)],
    now: Annotated[datetime, Depends(get_now)],
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, Any]:
    user = users.authenticate(session, authorization)
    return reading_goal.progress(session, user, now)


@router.put("/user/reading-goal")
def set_reading_goal(
    session: Annotated[Session, Depends(get_session)],
    now: Annotated[datetime, Depends(get_now)],
    authorization: Annotated[str | None, Header()] = None,
    body: Annotated[Any, Body()] = None,
) -> dict[str, Any]:
    # Kimlik kontrolü alan doğrulamasından önce yapılır.
    user = users.authenticate(session, authorization)
    reading_goal.set_goal(session, user, body)
    return reading_goal.progress(session, user, now)


@router.delete("/user/reading-goal", status_code=status.HTTP_204_NO_CONTENT)
def delete_reading_goal(
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> Response:
    user = users.authenticate(session, authorization)
    reading_goal.remove(session, user)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
