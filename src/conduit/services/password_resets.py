import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy.orm import Session

from conduit.core.config import web_url
from conduit.core.errors import ApiError
from conduit.core.security import hash_password
from conduit.repositories import password_resets
from conduit.services import mail
from conduit.services.validation import INVALID, require_user_fields

TOKEN_LIFETIME = timedelta(hours=1)


def _hash(token: str) -> str:
    # Token rastgele ve uzundur; aranabilmesi için salt'sız hızlı hash yeterlidir.
    return hashlib.sha256(token.encode()).hexdigest()


def request_reset(session: Session, body: Any) -> None:
    """E-posta kayıtlıysa yeni bağlantıyı gönderir; kayıtlı olmayan adres için hiçbir şey yapmaz."""
    # E-posta girişteki gibi doğrulanır.
    fields = require_user_fields(body, ("email",), limit_length=False)
    token = secrets.token_urlsafe(32)
    expires_at = datetime.now(UTC) + TOKEN_LIFETIME
    address = password_resets.replace_for_email(session, fields["email"], _hash(token), expires_at)
    if address is None:
        return
    link = f"{web_url()}/reset-password?token={token}"
    text = f"Set a new password using this link. It is valid for 1 hour and can be used once.\n\n{link}\n"
    mail.send(mail.Mail(to=address, subject="Reset your password", body=text))


def reset_password(session: Session, body: Any) -> None:
    """Geçerli token'ın hesabına yeni şifreyi yazar ve token'ı tüketir."""
    fields = require_user_fields(body, ("token", "password"), limit_length=False)
    token_hash = _hash(fields["token"])
    invalid = ApiError(422, {"token": [INVALID]})
    user_id = password_resets.find_user_id(session, token_hash, datetime.now(UTC))
    if user_id is None:
        raise invalid
    # Şifre, satır kilitlenmeden önce hash'lenir.
    password_hash = hash_password(fields["password"])
    if not password_resets.consume(session, user_id, token_hash, password_hash, datetime.now(UTC)):
        raise invalid
