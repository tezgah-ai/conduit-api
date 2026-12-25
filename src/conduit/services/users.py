from typing import Any

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from conduit.core.errors import ApiError
from conduit.core.security import decode_token, hash_password, verify_password
from conduit.models.user import User
from conduit.repositories import users
from conduit.services.validation import require_user_fields

TAKEN = "has already been taken"


def _reject_taken(session: Session, username: str, email: str) -> None:
    errors: dict[str, list[str]] = {}
    if users.get_by_username(session, username) is not None:
        errors["username"] = [TAKEN]
    if users.get_by_email(session, email) is not None:
        errors["email"] = [TAKEN]
    if errors:
        raise ApiError(409, errors)


def register(session: Session, body: Any) -> User:
    fields = require_user_fields(body, ("username", "email", "password"))
    _reject_taken(session, fields["username"], fields["email"])
    user = User(
        username=fields["username"],
        email=fields["email"],
        password_hash=hash_password(fields["password"]),
    )
    try:
        users.add(session, user)
    except IntegrityError:
        # Aynı anda gelen başka bir kayıt, kontrol ile insert arasında değeri almış olabilir.
        session.rollback()
        _reject_taken(session, fields["username"], fields["email"])
        raise
    return user


def log_in(session: Session, body: Any) -> User:
    fields = require_user_fields(body, ("email", "password"))
    user = users.get_by_email(session, fields["email"])
    if user is None or not verify_password(fields["password"], user.password_hash):
        raise ApiError(401, {"credentials": ["invalid"]})
    return user


def authenticate(session: Session, authorization: str | None) -> User:
    """`Authorization: Token <jwt>` header'ının sahibi olan kullanıcı."""
    scheme, _, token = (authorization or "").partition(" ")
    if scheme != "Token" or not token:
        raise ApiError(401, {"token": ["is missing"]})
    user_id = decode_token(token)
    user = None if user_id is None else users.get_by_id(session, user_id)
    if user is None:
        raise ApiError(401, {"token": ["is invalid"]})
    return user
