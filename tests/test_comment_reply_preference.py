"""Makale yazarının yorumuna cevapta `comment` tercihi: `comment` ve `reply` kararları aynı değerden verilir."""
import secrets
from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, text

from conduit.core.database import get_engine
from conduit.main import app

PASSWORD = "jakejake"


def _call(method, path, **kwargs):
    """Her request kendi veritabanı bağlantısını kullanır; sunucu hatası status olarak döner."""
    return TestClient(app, raise_server_exceptions=False).request(method, path, **kwargs)


@pytest.fixture
def committed():
    """Gerçekten commit edilen veri: `writer`ın makalesinde kendi yorumu ve `veli`. Sonda hesaplar silinir."""
    data = {"headers": {}, "usernames": {}}
    try:
        for key in ("writer", "veli"):
            username = f"{key}-{secrets.token_hex(6)}"
            user = {"username": username, "email": f"{username}@jake.jake", "password": PASSWORD}
            response = _call("POST", "/api/users", json={"user": user})
            assert response.status_code == 201
            data["headers"][key] = {"Authorization": f"Token {response.json()['user']['token']}"}
            data["usernames"][key] = username
        article = {"title": f"preference {secrets.token_hex(6)}", "description": "d", "body": "b"}
        response = _call("POST", "/api/articles", headers=data["headers"]["writer"], json={"article": article})
        assert response.status_code == 201
        comments = f"/api/articles/{response.json()['article']['slug']}/comments"
        response = _call("POST", comments, headers=data["headers"]["writer"], json={"comment": {"body": "üst"}})
        assert response.status_code == 201
        data["replies"] = f"{comments}/{response.json()['comment']['id']}/replies"
        yield data
    finally:
        for headers in data["headers"].values():
            _call("DELETE", "/api/user", headers=headers, json={"user": {"password": PASSWORD}})


def _set(headers, **preferences):
    response = _call("PUT", "/api/user", headers=headers, json={"user": {"notificationPreferences": preferences}})
    assert response.status_code == 200, response.text


def _reply(data):
    response = _call("POST", data["replies"], headers=data["headers"]["veli"], json={"comment": {"body": "cevap"}})
    assert response.status_code == 201, response.text


def _types(headers):
    """Kullanıcının bildirim türleri, ada göre sıralı."""
    response = _call("GET", "/api/notifications", headers=headers)
    assert response.status_code == 200
    return sorted(item["type"] for item in response.json()["notifications"])


def _user_id(username):
    with get_engine().connect() as conn:
        return conn.execute(text("SELECT id FROM users WHERE username = :name"), {"name": username}).scalar_one()


@contextmanager
def _changed_after_first_read(data, value):
    """`writer`ın `comment` tercihi ilk okunduktan hemen sonra, ayrı bir transaction'da `value` yapılır.

    İlk okuma: `notify_comment` sütununu kullanan ve isteği yapan `veli`yi yüklemeyen ilk sorgu.
    Verilen listeye değişiklik yapılınca bir eleman eklenir.
    """
    writer_id = _user_id(data["usernames"]["writer"])
    replier_id = _user_id(data["usernames"]["veli"])
    engine = get_engine()
    changes = []

    def change(conn, cursor, statement, parameters, context, executemany):
        sql = statement.lstrip().lower()
        if changes or not sql.startswith(("select", "with")) or "notify_comment" not in sql:
            return
        if isinstance(parameters, dict) and replier_id in parameters.values():
            return
        changes.append(value)
        with engine.begin() as other:
            # Okuyan istek satırı kilitlediyse test sonsuza kadar beklemez.
            other.execute(text("SET LOCAL lock_timeout = '5s'"))
            other.execute(
                text("UPDATE users SET notify_comment = :value WHERE id = :id"), {"value": value, "id": writer_id}
            )

    event.listen(engine, "after_cursor_execute", change)
    try:
        yield changes
    finally:
        event.remove(engine, "after_cursor_execute", change)


@pytest.mark.parametrize(("enabled", "expected"), [(True, "comment"), (False, "reply")], ids=["on", "off"])
def test_article_author_gets_one_type_by_comment_preference(committed, record_property, enabled, expected):
    record_property("wi", "fix-reply-preference-double-read#1.1")
    writer = committed["headers"]["writer"]
    _set(writer, comment=enabled)

    _reply(committed)

    assert _types(writer) == [expected]


@pytest.mark.parametrize(
    ("before", "expected"), [(True, "comment"), (False, "reply")], ids=["on-to-off", "off-to-on"]
)
def test_preference_changed_during_reply_gives_one_notification(committed, record_property, before, expected):
    record_property("wi", "fix-reply-preference-double-read#1.2")
    writer = committed["headers"]["writer"]
    _set(writer, comment=before, reply=True)

    with _changed_after_first_read(committed, not before) as changes:
        _reply(committed)

    assert changes == [not before], "`comment` tercihi cevap sırasında okunmadı"
    current = _call("GET", "/api/user", headers=writer).json()["user"]["notificationPreferences"]
    assert current["comment"] is (not before)
    assert _types(writer) == [expected]


def test_reply_with_comment_and_reply_disabled_creates_no_notification(committed, record_property):
    record_property("wi", "fix-reply-preference-double-read#1.3")
    writer = committed["headers"]["writer"]
    _set(writer, comment=False, reply=False, mention=True)

    _reply(committed)

    assert _types(writer) == []
