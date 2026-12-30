"""Şimdiki zaman; testte `app.dependency_overrides[get_now]` ile değiştirilir."""
from datetime import UTC, datetime


def get_now() -> datetime:
    """Timezone'lu şimdiki zaman (FastAPI dependency'si)."""
    return datetime.now(UTC)
