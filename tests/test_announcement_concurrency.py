"""Aynı anda gelen duyuru istekleri ve duyuru yayımlanırken silinen takipçi hesabı."""
import secrets
import threading
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event

from conduit.core.database import get_engine
from conduit.main import app

PASSWORD = "jakejake"
# `before`: yazma henüz yapılmamıştır. `after`: yazılmış ama commit edilmemiştir.
MOMENTS = pytest.mark.parametrize(
    "moment", ["before_cursor_execute", "after_cursor_execute"], ids=["before", "after"]
)


def _call(method, path, **kwargs):
    """Her request kendi veritabanı bağlantısını kullanır; sunucu hatası status olarak döner."""
    return TestClient(app, raise_server_exceptions=False).request(method, path, **kwargs)


def _register(username):
    user = {"username": username, "email": f"{username}@jake.jake", "password": PASSWORD}
    response = _call("POST", "/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _delete_account(headers):
    return _call("DELETE", "/api/user", headers=headers, json={"user": {"password": PASSWORD}})


@pytest.fixture
def committed():
    """Gerçekten commit edilen veri: bir yazar ve iki takipçisi. Sonda hesaplar silinir."""
    suffix = secrets.token_hex(6)
    names = {role: f"an-{role}-{suffix}" for role in ("writer", "leaving", "staying")}
    data = {"name": names["writer"]}
    try:
        for role, username in names.items():
            data[role] = _register(username)
        for role in ("leaving", "staying"):
            response = _call("POST", f"/api/profiles/{names['writer']}/follow", headers=data[role])
            assert response.status_code == 200
        yield data
    finally:
        for role in names:
            if role in data:
                _delete_account(data[role])


@contextmanager
def _paused(moment, write):
    """`write` ile başlayan ilk cümleyi çalıştıran request'i `release` set edilene kadar bekletir."""
    reached, release = threading.Event(), threading.Event()
    lock = threading.Lock()

    def pause(conn, cursor, statement, parameters, context, executemany):
        if write not in statement.upper():
            return
        with lock:
            if reached.is_set():
                return
            reached.set()
        release.wait(15)

    engine = get_engine()
    event.listen(engine, moment, pause)
    try:
        yield reached, release
    finally:
        release.set()
        event.remove(engine, moment, pause)


def _interleave(moment, write, first_request, second_request):
    """İlk request yazarken ikincisini başlatır; iki response'u döner.

    İkinci request ilkinin kilidini bekleyebilir; bu yüzden ilk request en geç bir saniye sonra devam eder.
    """
    with ThreadPoolExecutor(max_workers=2) as pool:
        with _paused(moment, write) as (reached, release):
            first = pool.submit(first_request)
            while not reached.is_set() and not first.done():
                reached.wait(0.05)
            assert reached.is_set(), f"yazma yapılmadı: {first.result().status_code}"
            second = pool.submit(second_request)
            wait([second], timeout=1)
            release.set()
            return first.result(timeout=30), second.result(timeout=30)


def _publish_request(committed, body):
    payload = {"announcement": {"body": body}}
    return lambda: _call("POST", "/api/announcements", headers=committed["writer"], json=payload)


def _notifications(headers):
    response = _call("GET", "/api/notifications", headers=headers)
    assert response.status_code == 200
    return response.json()


@MOMENTS
def test_concurrent_posts_publish_only_one(committed, record_property, moment):
    record_property("wi", "add-follower-announcements#1.2")

    responses = _interleave(
        moment, "INSERT INTO ", _publish_request(committed, "birinci"), _publish_request(committed, "ikinci")
    )

    assert sorted(response.status_code for response in responses) == [201, 422]
    refused = next(response for response in responses if response.status_code == 422)
    assert refused.json() == {"errors": {"announcement": ["daily limit reached"]}}
    assert _notifications(committed["staying"])["notificationsCount"] == 1


@MOMENTS
@pytest.mark.parametrize("write", ["INSERT INTO ", "INSERT INTO NOTIFICATIONS"], ids=["first-write", "notifications"])
def test_follower_deleted_while_publishing_gives_no_server_error(committed, record_property, moment, write):
    record_property("wi", "add-follower-announcements#1.7")

    published, deleted = _interleave(
        moment,
        write,
        _publish_request(committed, "duyuru"),
        lambda: _delete_account(committed["leaving"]),
    )

    assert published.status_code == 201, published.text
    assert deleted.status_code == 204, deleted.text
    assert _notifications(committed["staying"])["notificationsCount"] == 1
    latest = _call("GET", "/api/announcements/latest", params={"author": committed["name"]})
    assert latest.json()["announcement"]["body"] == "duyuru"
