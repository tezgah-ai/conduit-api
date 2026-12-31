"""Aynı anda gelen hatırlatma kurma istekleri, kurulurken silinen makale ve eşzamanlı teslim."""
import secrets
import threading
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, event, func, or_, select, update

from conduit.core.database import get_engine
from conduit.main import app

CHANGE = "add-article-reminders"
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
        article = {"title": f"remind {suffix}", "description": "d", "body": "b"}
        response = _call("POST", "/api/articles", headers=data["writer"], json={"article": article})
        assert response.status_code == 201
        data["slug"] = response.json()["article"]["slug"]
        data["reader_name"] = usernames[1]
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


def _table():
    from conduit.models.article_reminder import ArticleReminder

    return ArticleReminder.__tablename__


def _put_request(committed, days=1):
    remind_at = (datetime.now(UTC) + timedelta(days=days)).isoformat()
    body = {"reminder": {"remindAt": remind_at}}
    return lambda: _call(
        "PUT", f"/api/articles/{committed['slug']}/reminder", headers=committed["reader"], json=body
    )


def _reminder_count(committed):
    response = _call("GET", "/api/user/reminders", headers=committed["reader"])
    assert response.status_code == 200
    return response.json()["remindersCount"]


def _stored(committed):
    """Okuyucunun veritabanındaki hatırlatma sayısı."""
    from conduit.models.article_reminder import ArticleReminder
    from conduit.models.user import User

    user_id = select(User.id).where(User.username == committed["reader_name"]).scalar_subquery()
    query = select(func.count()).select_from(ArticleReminder).where(ArticleReminder.user_id == user_id)
    with get_engine().connect() as conn:
        return conn.execute(query).scalar_one()


@MOMENTS
def test_concurrent_puts_both_succeed_and_leave_one_record(committed, record_property, moment):
    record_property("wi", f"{CHANGE}#1.2")

    first, second = _interleave(_table(), moment, _put_request(committed, 1), _put_request(committed, 7))

    assert (first.status_code, second.status_code) == (200, 200)
    assert _reminder_count(committed) == 1
    assert _stored(committed) == 1


@MOMENTS
def test_article_deleted_while_reminder_is_set_gives_no_server_error(committed, record_property, moment):
    record_property("wi", f"{CHANGE}#1.7")

    saved, deleted = _interleave(
        _table(),
        moment,
        _put_request(committed),
        lambda: _call("DELETE", f"/api/articles/{committed['slug']}", headers=committed["writer"]),
    )

    assert deleted.status_code == 204
    assert saved.status_code in (200, 404)
    assert _reminder_count(committed) == 0


@MOMENTS
def test_article_removed_for_good_while_reminder_is_set_gives_no_server_error(
    committed, record_property, moment
):
    """Yazarın hesabı silinince makale kalıcı olarak gider."""
    record_property("wi", f"{CHANGE}#1.7")

    saved, deleted = _interleave(
        _table(),
        moment,
        _put_request(committed),
        lambda: _call("DELETE", "/api/user", headers=committed["writer"], json={"user": {"password": PASSWORD}}),
    )

    assert deleted.status_code == 204
    assert saved.status_code in (200, 404)
    assert _stored(committed) == 0


@MOMENTS
@pytest.mark.parametrize("other", ["/api/notifications", "/api/user/export"], ids=["notifications", "export"])
def test_concurrent_reads_deliver_exactly_one_notification(committed, record_property, moment, other):
    record_property("wi", f"{CHANGE}#1.7")
    from conduit.models.article_reminder import ArticleReminder
    from conduit.models.user import User

    reader = committed["reader"]
    assert _put_request(committed)().status_code == 200
    user_id = select(User.id).where(User.username == committed["reader_name"]).scalar_subquery()
    past = datetime.now(UTC) - timedelta(minutes=1)
    with get_engine().begin() as conn:
        conn.execute(update(ArticleReminder).where(ArticleReminder.user_id == user_id).values(remind_at=past))

    first, second = _interleave(
        "notifications",
        moment,
        lambda: _call("GET", "/api/notifications", headers=reader),
        lambda: _call("GET", other, headers=reader),
    )

    assert (first.status_code, second.status_code) == (200, 200)
    response = _call("GET", "/api/notifications", headers=reader)
    assert response.status_code == 200
    assert [item["type"] for item in response.json()["notifications"]] == ["reminder"]
    assert _stored(committed) == 0
