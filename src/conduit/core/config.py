import os
import secrets


def database_url() -> str:
    url = os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError("DATABASE_URL tanımlı değil")
    return url


def jwt_secret() -> str:
    """`JWT_SECRET` tanımlı değilse rastgele bir secret üretir; token'lar process ile birlikte geçersizleşir."""
    return os.environ.get("JWT_SECRET") or secrets.token_urlsafe(48)


def app_commit() -> str:
    """Çalışan kodun commit'i; deploy adapter'ı verir."""
    return os.environ.get("APP_COMMIT", "")
