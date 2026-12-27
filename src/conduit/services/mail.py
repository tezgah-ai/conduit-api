"""Mail gönderiminin tek arayüzü.

Gerçek bir mail servisi bağlı değildir. `MAIL_TEST_MAILBOX=1` iken mailler process belleğindeki test posta
kutusunda saklanır.
"""
import logging
from dataclasses import dataclass

from conduit.core.config import mail_test_mailbox

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Mail:
    to: str
    subject: str
    body: str


_test_mailbox: list[Mail] = []


def send(mail: Mail) -> None:
    if mail_test_mailbox():
        _test_mailbox.append(mail)
    else:
        # Gövde token taşıyabilir; log'a mailin içeriği yazılmaz.
        logger.warning("Mail gönderilmedi: mail servisi tanımlı değil")


def mailbox(to: str) -> list[Mail]:
    """Test posta kutusunda `to` adresine yazılanlar, en yeni önce."""
    return [mail for mail in reversed(_test_mailbox) if mail.to.lower() == to.lower()]
