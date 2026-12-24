import os


def database_url() -> str:
    url = os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError("DATABASE_URL tanımlı değil")
    return url


def app_commit() -> str:
    """Çalışan kodun commit'i; deploy adapter'ı verir."""
    return os.environ.get("APP_COMMIT", "")
