from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, Header, Response, status
from sqlalchemy.orm import Session

from conduit.api.exports import export_response
from conduit.api.rss import opml
from conduit.core.database import get_session
from conduit.core.retry import RetryOnDeletedRoute
from conduit.core.security import create_token
from conduit.models.user import User
from conduit.services import exports, follows, users

router = APIRouter(route_class=RetryOnDeletedRoute)


def _user_response(user: User) -> dict[str, dict[str, Any]]:
    return {
        "user": {
            "username": user.username,
            "email": user.email,
            "bio": user.bio,
            "image": user.image,
            "links": user.links,
            "hideCovers": user.hide_covers,
            "acceptsQuestions": user.accepts_questions,
            "notificationPreferences": user.notification_preferences,
            "token": create_token(user.id),
        }
    }


# Gövde `Any` alınır: alan doğrulaması ve `errors` gövdesi service katmanındadır.
@router.post("/users", status_code=status.HTTP_201_CREATED)
def register(
    session: Annotated[Session, Depends(get_session)], body: Annotated[Any, Body()] = None
) -> dict[str, dict[str, Any]]:
    return _user_response(users.register(session, body))


@router.post("/users/login")
def log_in(
    session: Annotated[Session, Depends(get_session)], body: Annotated[Any, Body()] = None
) -> dict[str, dict[str, Any]]:
    return _user_response(users.log_in(session, body))


@router.get("/user")
def read_current_user(
    session: Annotated[Session, Depends(get_session)], authorization: Annotated[str | None, Header()] = None
) -> dict[str, dict[str, Any]]:
    return _user_response(users.authenticate(session, authorization))


@router.get("/user/export")
def export_current_user(
    session: Annotated[Session, Depends(get_session)], authorization: Annotated[str | None, Header()] = None
) -> dict[str, Any]:
    user = users.authenticate(session, authorization)
    return export_response(exports.collect(session, user))


@router.get("/user/following/opml")
def export_following_opml(
    session: Annotated[Session, Depends(get_session)], authorization: Annotated[str | None, Header()] = None
) -> Response:
    user = users.authenticate(session, authorization)
    return opml(follows.following_usernames(session, user))


@router.put("/user")
def update_current_user(
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
    body: Annotated[Any, Body()] = None,
) -> dict[str, dict[str, Any]]:
    # Kimlik kontrolü alan doğrulamasından önce yapılır.
    user = users.authenticate(session, authorization)
    return _user_response(users.update(session, user, body))


@router.delete("/user", status_code=status.HTTP_204_NO_CONTENT)
def delete_current_user(
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
    body: Annotated[Any, Body()] = None,
) -> Response:
    # Kimlik kontrolü şifre kontrolünden önce yapılır.
    user = users.authenticate(session, authorization)
    users.delete(session, user, body)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
