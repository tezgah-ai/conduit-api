from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, Header, status
from sqlalchemy.orm import Session

from conduit.core.database import get_session
from conduit.core.security import create_token
from conduit.models.user import User
from conduit.services import users

router = APIRouter()


def _user_response(user: User) -> dict[str, dict[str, str | None]]:
    return {
        "user": {
            "username": user.username,
            "email": user.email,
            "bio": user.bio,
            "image": user.image,
            "token": create_token(user.id),
        }
    }


# Gövde `Any` alınır: alan doğrulaması ve `errors` gövdesi service katmanındadır.
@router.post("/users", status_code=status.HTTP_201_CREATED)
def register(
    session: Annotated[Session, Depends(get_session)], body: Annotated[Any, Body()] = None
) -> dict[str, dict[str, str | None]]:
    return _user_response(users.register(session, body))


@router.post("/users/login")
def log_in(
    session: Annotated[Session, Depends(get_session)], body: Annotated[Any, Body()] = None
) -> dict[str, dict[str, str | None]]:
    return _user_response(users.log_in(session, body))


@router.get("/user")
def read_current_user(
    session: Annotated[Session, Depends(get_session)], authorization: Annotated[str | None, Header()] = None
) -> dict[str, dict[str, str | None]]:
    return _user_response(users.authenticate(session, authorization))


@router.put("/user")
def update_current_user(
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
    body: Annotated[Any, Body()] = None,
) -> dict[str, dict[str, str | None]]:
    # Kimlik kontrolü alan doğrulamasından önce yapılır.
    user = users.authenticate(session, authorization)
    return _user_response(users.update(session, user, body))
