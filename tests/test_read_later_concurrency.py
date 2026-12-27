"""Aynı anda gelen okuma listesine ekleme istekleri ve eklenirken silinen makale."""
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
        article = {"title": f"later {suffix}", "description": "d", "body": "b"}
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
    """Okuma listesi kaydını ilk yazan request'i `release` set edilene kadar bekletir."""
    from conduit.models.read_later import ReadLater

    write = f"INSERT INTO {ReadLater.__tablename__}".upper()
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
    """İlk request kaydı yazarken ikincisini başlatır; iki response'u döner.

    İkinci request ilkinin kilidini bekleyebilir; bu yüzden ilk request en geç bir saniye sonra devam eder.
    """
    with ThreadPoolExecutor(max_workers=2) as pool:
        with _paused(moment) as (reached, release):
            first = pool.submit(first_request)
            while not reached.is_set() and not first.done():
                reached.wait(0.05)
            assert reached.is_set(), f"okuma listesi kaydı yazılmadı: {first.result().status_code}"
            second = pool.submit(second_request)
            wait([second], timeout=1)
            release.set()
            return first.result(timeout=30), second.result(timeout=30)


def _save_request(committed):
    return lambda: _call("POST", f"/api/articles/{committed['slug']}/read-later", headers=committed["reader"])


def _saved_count(committed):
    response = _call("GET", "/api/user/read-later", headers=committed["reader"])
    assert response.status_code == 200
    return response.json()["articlesCount"]


@MOMENTS
def test_concurrent_same_saves_both_succeed_and_add_one_record(committed, record_property, moment):
    record_property("wi", "add-read-later#1.5")
    request = _save_request(committed)

    first, second = _interleave(moment, request, request)

    assert first.status_code == 200
    assert second.status_code == 200
    assert first.json()["article"]["readLater"] is True
    assert second.json()["article"]["readLater"] is True
    assert _saved_count(committed) == 1


@MOMENTS
def test_article_deleted_while_being_saved_gives_no_server_error(committed, record_property, moment):
    record_property("wi", "add-read-later#1.5")

    saved, deleted = _interleave(
        moment,
        _save_request(committed),
        lambda: _call("DELETE", f"/api/articles/{committed['slug']}", headers=committed["writer"]),
    )

    assert deleted.status_code == 204
    assert saved.status_code in (200, 404)
    assert _saved_count(committed) == 0
