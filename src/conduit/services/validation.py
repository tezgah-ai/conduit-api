"""Request gövdesindeki `user` nesnesinin alan doğrulaması."""
from typing import Any

from email_validator import EmailNotValidError, validate_email

from conduit.core.errors import ApiError

BLANK = "can't be blank"
INVALID = "is invalid"


def _is_text(value: Any) -> bool:
    """Veritabanında saklanabilen bir string mi? (NUL ve eşleşmemiş surrogate saklanamaz.)"""
    if not isinstance(value, str) or "\x00" in value:
        return False
    try:
        value.encode()
    except UnicodeEncodeError:
        return False
    return True


def _is_email(value: str) -> bool:
    try:
        validate_email(value, check_deliverability=False)
    except EmailNotValidError:
        return False
    return True


def require_user_fields(body: Any, fields: tuple[str, ...]) -> dict[str, str]:
    """Zorunlu alanları gönderildiği gibi döner; eksik ya da hatalı alan varsa 422 üretir."""
    user = body.get("user") if isinstance(body, dict) else None
    if not isinstance(user, dict):
        user = {}

    errors: dict[str, list[str]] = {}
    for field in fields:
        value = user.get(field)
        if value is None or value == "":
            errors[field] = [BLANK]
        elif not _is_text(value) or (field == "email" and not _is_email(value)):
            errors[field] = [INVALID]
    if errors:
        raise ApiError(422, errors)
    return {field: user[field] for field in fields}
