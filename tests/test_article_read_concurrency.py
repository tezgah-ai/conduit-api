"""Aynı anda gelen okuma istekleri ve okunurken silinen makale ya da hesap."""
import secrets
import threading
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, event, select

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


@pytest.fixture
def committed():
    """Gerçekten commit edilen veri: bir yazar, bir okuyucu ve bir makale. Sonda silinir."""
    suffix = secrets.token_hex(6)
    usernames = (f"author-{suffix}", f"reader-{suffix}")
    try:
        data = {"writer": _register(usernames[0]), "reader": _register(usernames[1])}
        article = {"title": f"read {suffix}", "description": "d", "body": "b"}
        response = _call("POST", "/api/articles", headers=data["writer"], json={"article": article})
        assert response.status_code == 201
        data["slug"] = response.json()["article"]["slug"]
        yield data
    finally:
        _remove_committed(usernames)


def _remove_committed(usernames):
    from conduit.models.article import Article
    from conduit.models.user import User

    with get_engine().begin() as conn:
        ids = list(conn.scalars(select(User.id).where(User.username.in_(usernames))))
        conn.execute(delete(Article).where(Article.author_id.in_(ids)))
        conn.execute(delete(User).where(User.id.in_(ids)))


@contextmanager
def _paused(moment):
    """Okuma kaydını ilk yazan request'i `release` set edilene kadar bekletir."""
    from conduit.models.read import ArticleRead

    write = f"INSERT INTO {ArticleRead.__tablename__}".upper()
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


def _interleave(moment, first_request, second_request):
    """İlk request okuma kaydını yazarken ikincisini başlatır; iki response'u döner.

    İkinci request ilkinin kilidini bekleyebilir; bu yüzden ilk request en geç bir saniye sonra devam eder.
    """
    with ThreadPoolExecutor(max_workers=2) as pool:
        with _paused(moment) as (reached, release):
            first = pool.submit(first_request)
            while not reached.is_set() and not first.done():
                reached.wait(0.05)
            assert reached.is_set(), f"okuma kaydı yazılmadı: {first.result().status_code}"
            second = pool.submit(second_request)
            wait([second], timeout=1)
            release.set()
            return first.result(timeout=30), second.result(timeout=30)


def _read_request(committed, **kwargs):
    return lambda: _call("POST", f"/api/articles/{committed['slug']}/reads", **kwargs)


@MOMENTS
@pytest.mark.parametrize("kind", ["user", "reader-id"])
def test_concurrent_same_reads_succeed_and_count_once(committed, record_property, moment, kind):
    record_property("wi", "add-read-count#1.4")
    kwargs = {"headers": committed["reader"]} if kind == "user" else {"json": {"readerId": "browser-1"}}
    request = _read_request(committed, **kwargs)

    first, second = _interleave(moment, request, request)

    assert first.status_code == 204
    assert second.status_code == 204
    response = _call("GET", f"/api/articles/{committed['slug']}/reads", headers=committed["writer"])
    assert response.status_code == 200
    assert response.json() == {"readCount": 1}


@MOMENTS
def test_article_deleted_while_being_read_gives_no_server_error(committed, record_property, moment):
    record_property("wi", "add-read-count#1.2")

    read, deleted = _interleave(
        moment,
        _read_request(committed, headers=committed["reader"]),
        lambda: _call("DELETE", f"/api/articles/{committed['slug']}", headers=committed["writer"]),
    )

    assert deleted.status_code == 204
    assert read.status_code in (204, 404)


@MOMENTS
def test_account_deleted_while_reading_gives_no_server_error(committed, record_property, moment):
    record_property("wi", "add-read-count#1.2")

    read, deleted = _interleave(
        moment,
        _read_request(committed, headers=committed["reader"]),
        lambda: _call("DELETE", "/api/user", headers=committed["reader"], json={"user": {"password": PASSWORD}}),
    )

    assert deleted.status_code == 204
    assert read.status_code < 500
    response = _call("GET", f"/api/articles/{committed['slug']}/reads", headers=committed["writer"])
    assert response.json() == {"readCount": 0}
