"""Aynı kullanıcının aynı anda gelen okumalarında `goal` bildirimi: tam bir tane."""
import secrets
import threading
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, event, or_, select

from conduit.core.database import get_engine
from conduit.main import app

PASSWORD = "jakejake"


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
    """Gerçekten commit edilen veri: bir yazar, bir okuyucu ve iki makale. Sonda silinir."""
    suffix = secrets.token_hex(6)
    usernames = (f"author-{suffix}", f"reader-{suffix}")
    try:
        writer = _register(usernames[0])
        data = {"reader": _register(usernames[1]), "slugs": []}
        for number in range(2):
            article = {"title": f"goal {number} {suffix}", "description": "d", "body": "b"}
            response = _call("POST", "/api/articles", headers=writer, json={"article": article})
            assert response.status_code == 201
            data["slugs"].append(response.json()["article"]["slug"])
        yield data
    finally:
        _remove_committed(usernames)


def _remove_committed(usernames):
    from conduit.models.article import Article
    from conduit.models.notification import Notification
    from conduit.models.user import User

    with get_engine().begin() as conn:
        ids = list(conn.scalars(select(User.id).where(User.username.in_(usernames))))
        conn.execute(delete(Notification).where(or_(Notification.recipient_id.in_(ids), Notification.actor_id.in_(ids))))
        conn.execute(delete(Article).where(Article.author_id.in_(ids)))
        conn.execute(delete(User).where(User.id.in_(ids)))


@contextmanager
def _paused(table, moment):
    """`table`a ilk yazan request'i `release` set edilene kadar bekletir."""
    write = f"INSERT INTO {table} ".upper()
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


def _interleave(table, moment, first_request, second_request):
    """İlk request `table`a yazarken ikincisini başlatır; iki response'u döner.

    İkinci request ilkinin kilidini bekleyebilir; bu yüzden ilk request en geç bir saniye sonra devam eder.
    """
    with ThreadPoolExecutor(max_workers=2) as pool:
        with _paused(table, moment) as (reached, release):
            first = pool.submit(first_request)
            while not reached.is_set() and not first.done():
                reached.wait(0.05)
            assert reached.is_set(), f"`{table}` yazılmadı: {first.result().status_code}"
            second = pool.submit(second_request)
            wait([second], timeout=1)
            release.set()
            return first.result(timeout=30), second.result(timeout=30)


@pytest.mark.parametrize("moment", ["before_cursor_execute", "after_cursor_execute"], ids=["before", "after"])
@pytest.mark.parametrize("table", ["reading_history", "notifications"])
@pytest.mark.parametrize(
    ("goal", "second_article"), [(2, 1), (1, 1), (1, 0)], ids=["both-needed", "either-reaches", "same-article"]
)
def test_concurrent_reads_notify_exactly_once(committed, record_property, moment, table, goal, second_article):
    record_property("wi", "add-reading-goal-notification#1.4")
    reader = committed["reader"]
    assert _call("PUT", "/api/user/reading-goal", headers=reader, json={"goal": goal}).status_code == 200
    first_slug, second_slug = committed["slugs"][0], committed["slugs"][second_article]

    first, second = _interleave(
        table,
        moment,
        lambda: _call("POST", f"/api/articles/{first_slug}/reads", headers=reader),
        lambda: _call("POST", f"/api/articles/{second_slug}/reads", headers=reader),
    )

    assert (first.status_code, second.status_code) == (204, 204)
    response = _call("GET", "/api/notifications", headers=reader)
    assert response.status_code == 200
    assert [item["type"] for item in response.json()["notifications"]] == ["goal"]
