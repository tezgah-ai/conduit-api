"""Aynı anda gelen sabitleme istekleri ve sabitlenirken silinen makale ya da hesap."""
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
# Sabit makale kaydını yazan ifadeler.
PIN_WRITES = ("INSERT INTO PINS", "UPDATE PINS", "DELETE FROM PINS")
# `before`: yazma henüz yapılmamıştır. `after`: yazılmış ama commit edilmemiştir.
MOMENTS = pytest.mark.parametrize(
    "moment", ["before_cursor_execute", "after_cursor_execute"], ids=["before", "after"]
)


def _call(method, path, **kwargs):
    """Her request kendi veritabanı bağlantısını kullanır; sunucu hatası status olarak döner."""
    return TestClient(app, raise_server_exceptions=False).request(method, path, **kwargs)


@pytest.fixture
def committed():
    """Gerçekten commit edilen veri: bir yazar ve `A`, `B`, `C` makaleleri. Sonda silinir."""
    username = f"pinner-{secrets.token_hex(6)}"
    try:
        user = {"username": username, "email": f"{username}@jake.jake", "password": PASSWORD}
        response = _call("POST", "/api/users", json={"user": user})
        assert response.status_code == 201
        data = {"username": username, "headers": {"Authorization": f"Token {response.json()['user']['token']}"}}
        for name in ("A", "B", "C"):
            article = {"title": f"{username} {name}", "description": "d", "body": "b"}
            response = _call("POST", "/api/articles", headers=data["headers"], json={"article": article})
            assert response.status_code == 201
            data[name] = response.json()["article"]["slug"]
        yield data
    finally:
        _remove_committed(username)


def _remove_committed(username):
    from conduit.models.article import Article
    from conduit.models.user import User

    with get_engine().begin() as conn:
        ids = list(conn.scalars(select(User.id).where(User.username == username)))
        conn.execute(delete(Article).where(Article.author_id.in_(ids)))
        conn.execute(delete(User).where(User.id.in_(ids)))


@contextmanager
def _paused(moment):
    """Sabit kaydını ilk yazan request'i `release` set edilene kadar bekletir."""
    reached, release = threading.Event(), threading.Event()
    lock = threading.Lock()

    def pause(conn, cursor, statement, parameters, context, executemany):
        if not statement.lstrip().upper().startswith(PIN_WRITES):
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
    """İlk request sabit kaydını yazarken ikincisini başlatır; iki response'u döner.

    İkinci request ilkinin kilidini bekleyebilir; bu yüzden ilk request en geç bir saniye sonra devam eder.
    """
    with ThreadPoolExecutor(max_workers=2) as pool:
        with _paused(moment) as (reached, release):
            first = pool.submit(first_request)
            while not reached.is_set() and not first.done():
                reached.wait(0.05)
            assert reached.is_set(), f"sabit kaydı yazılmadı: {first.result().status_code}"
            second = pool.submit(second_request)
            wait([second], timeout=1)
            release.set()
            return first.result(timeout=30), second.result(timeout=30)


def _pin_request(committed, name, method="POST"):
    return lambda: _call(method, f"/api/articles/{committed[name]}/pin", headers=committed["headers"])


def _pinned(committed):
    """Sabit olan makalelerin adları."""
    names = []
    for name in ("A", "B", "C"):
        response = _call("GET", f"/api/articles/{committed[name]}")
        assert response.status_code == 200
        if response.json()["article"]["pinned"]:
            names.append(name)
    return names


@MOMENTS
@pytest.mark.parametrize("previous", [None, "C"], ids=["no-previous-pin", "previous-pin"])
def test_concurrent_pins_of_different_articles_leave_one_pin(committed, record_property, moment, previous):
    record_property("wi", "add-article-pinning#1.3")
    if previous:
        assert _pin_request(committed, previous)().status_code == 200

    first, second = _interleave(moment, _pin_request(committed, "A"), _pin_request(committed, "B"))

    assert first.status_code == 200
    assert second.status_code == 200
    assert _pinned(committed) in (["A"], ["B"])


@MOMENTS
def test_concurrent_pins_of_same_article_both_succeed(committed, record_property, moment):
    record_property("wi", "add-article-pinning#1.3")

    first, second = _interleave(moment, _pin_request(committed, "A"), _pin_request(committed, "A"))

    assert first.status_code == 200
    assert second.status_code == 200
    assert _pinned(committed) == ["A"]


@MOMENTS
def test_concurrent_unpin_and_pin_give_no_server_error(committed, record_property, moment):
    record_property("wi", "add-article-pinning#1.3")
    assert _pin_request(committed, "A")().status_code == 200

    first, second = _interleave(moment, _pin_request(committed, "A", "DELETE"), _pin_request(committed, "B"))

    assert first.status_code == 200
    assert second.status_code == 200
    assert _pinned(committed) == ["B"]


@MOMENTS
def test_article_deleted_while_being_pinned_gives_no_server_error(committed, record_property, moment):
    record_property("wi", "add-article-pinning#1.3")

    pinned, deleted = _interleave(
        moment,
        _pin_request(committed, "A"),
        lambda: _call("DELETE", f"/api/articles/{committed['A']}", headers=committed["headers"]),
    )

    assert deleted.status_code == 204
    assert pinned.status_code in (200, 404)
    assert _call("GET", f"/api/articles/{committed['A']}").status_code == 404
    listed = _call("GET", f"/api/articles?author={committed['username']}&pinnedFirst=true")
    assert listed.status_code == 200
    assert listed.json()["articlesCount"] == 2


@MOMENTS
def test_account_deleted_while_pinning_gives_no_server_error(committed, record_property, moment):
    record_property("wi", "add-article-pinning#1.3")

    pinned, deleted = _interleave(
        moment,
        _pin_request(committed, "A"),
        lambda: _call("DELETE", "/api/user", headers=committed["headers"], json={"user": {"password": PASSWORD}}),
    )

    assert deleted.status_code == 204
    assert pinned.status_code < 500
    assert _call("GET", f"/api/profiles/{committed['username']}").status_code == 404
