"""Response'ların ortak biçimleri."""
from datetime import UTC, datetime
from typing import Any

from conduit.models.user import User


def timestamp(value: datetime) -> str:
    """ISO 8601, UTC (`...Z`)."""
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def author_profile(author: User, following: bool = False) -> dict[str, Any]:
    """`following` verilmezse `False`: kullanıcı kendini takip edemediği için kendi içeriğinde doğrudur."""
    return {"username": author.username, "bio": author.bio, "image": author.image, "following": following}
