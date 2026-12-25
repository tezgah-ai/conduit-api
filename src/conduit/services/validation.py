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


def _user_object(body: Any) -> dict[str, Any]:
    user = body.get("user") if isinstance(body, dict) else None
    return user if isinstance(user, dict) else {}


def _required_error(field: str, value: Any) -> str | None:
    """Zorunlu bir alanın değerindeki hata; değer geçerliyse `None`."""
    if value is None or value == "":
        return BLANK
    if not _is_text(value) or (field == "email" and not _is_email(value)):
        return INVALID
    return None


def require_user_fields(body: Any, fields: tuple[str, ...]) -> dict[str, str]:
    """Zorunlu alanları gönderildiği gibi döner; eksik ya da hatalı alan varsa 422 üretir."""
    user = _user_object(body)

    errors: dict[str, list[str]] = {}
    for field in fields:
        error = _required_error(field, user.get(field))
        if error:
            errors[field] = [error]
    if errors:
        raise ApiError(422, errors)
    return {field: user[field] for field in fields}


def validate_user_update(body: Any) -> dict[str, str | None]:
    """Yalnızca gönderilen alanları döner; hatalı alan varsa 422 üretir.

    `bio` ve `image` için boş string ve `null` değeri `None` olur.
    """
    user = _user_object(body)

    fields: dict[str, str | None] = {}
    errors: dict[str, list[str]] = {}
    for field in ("email", "username", "password"):
        if field not in user:
            continue
        error = _required_error(field, user[field])
        if error:
            errors[field] = [error]
        else:
            fields[field] = user[field]
    for field in ("bio", "image"):
        if field not in user:
            continue
        value = user[field]
        if value is None or value == "":
            fields[field] = None
        elif not _is_text(value):
            errors[field] = [INVALID]
        else:
            fields[field] = value
    if errors:
        raise ApiError(422, errors)
    return fields
