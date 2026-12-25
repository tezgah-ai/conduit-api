"""Request gövdesindeki `user` ve `article` nesnelerinin alan doğrulaması."""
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


def _object(body: Any, key: str) -> dict[str, Any]:
    """Gövdedeki `key` nesnesi; yoksa ya da nesne değilse boş."""
    value = body.get(key) if isinstance(body, dict) else None
    return value if isinstance(value, dict) else {}


def _required_error(field: str, value: Any) -> str | None:
    """Zorunlu bir alanın değerindeki hata; değer geçerliyse `None`."""
    if value is None or value == "":
        return BLANK
    if not _is_text(value) or (field == "email" and not _is_email(value)):
        return INVALID
    return None


def require_user_fields(body: Any, fields: tuple[str, ...]) -> dict[str, str]:
    """Zorunlu alanları gönderildiği gibi döner; eksik ya da hatalı alan varsa 422 üretir."""
    user = _object(body, "user")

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
    user = _object(body, "user")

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


def _article_fields(article: dict[str, Any], required: tuple[str, ...]) -> dict[str, Any]:
    """`required` alanlarını ve gönderildiyse `tagList`i doğrular; tekrar eden etiket bir kez kalır."""
    fields: dict[str, Any] = {}
    errors: dict[str, list[str]] = {}
    for field in required:
        error = _required_error(field, article.get(field))
        if error:
            errors[field] = [error]
        else:
            fields[field] = article[field]
    if "tagList" in article:
        tags = article["tagList"]
        if isinstance(tags, list) and all(_is_text(tag) and tag for tag in tags):
            fields["tagList"] = list(dict.fromkeys(tags))
        else:
            errors["tagList"] = [INVALID]
    if errors:
        raise ApiError(422, errors)
    return fields


ARTICLE_TEXT_FIELDS = ("title", "description", "body")


def validate_article_create(body: Any) -> dict[str, Any]:
    """`title`, `description`, `body` ve `tagList` (gönderilmezse boş); hatalı alan varsa 422 üretir."""
    fields = _article_fields(_object(body, "article"), ARTICLE_TEXT_FIELDS)
    fields.setdefault("tagList", [])
    return fields


def validate_article_update(body: Any) -> dict[str, Any]:
    """Yalnızca gönderilen alanları döner; hatalı alan varsa 422 üretir."""
    article = _object(body, "article")
    sent = tuple(field for field in ARTICLE_TEXT_FIELDS if field in article)
    return _article_fields(article, sent)
