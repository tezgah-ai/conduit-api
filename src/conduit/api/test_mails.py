"""Test posta kutusu; yalnızca `MAIL_TEST_MAILBOX=1` olan ortamda çalışır."""
from dataclasses import asdict

from fastapi import APIRouter

from conduit.core.config import mail_test_mailbox
from conduit.core.errors import ApiError
from conduit.services import mail

router = APIRouter()


@router.get("/test/mails")
def read_test_mails(to: str = "") -> dict[str, list[dict[str, str]]]:
    if not mail_test_mailbox():
        raise ApiError(404, {"mails": ["not found"]})
    return {"mails": [asdict(item) for item in mail.mailbox(to)]}
