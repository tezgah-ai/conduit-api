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


def mail_test_mailbox() -> bool:
    """`MAIL_TEST_MAILBOX=1` ise mailler gönderilmez, test posta kutusunda saklanır."""
    return os.environ.get("MAIL_TEST_MAILBOX") == "1"


def web_url() -> str:
    """Web uygulamasının adresi; maildeki bağlantılar bununla kurulur."""
    return os.environ.get("WEB_URL", "").rstrip("/")


def password_hash_fast() -> bool:
    """`PASSWORD_HASH_FAST=1` ise parola hash'i ucuz ayarla hesaplanır. Yalnızca geçici preview environment'ı ve testler verir; verilmezse güvenli ayar geçerlidir."""
    return os.environ.get("PASSWORD_HASH_FAST") == "1"
