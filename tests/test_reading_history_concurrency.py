"""Aynı anda gelen okuma istekleri ve geçmiş yazılırken silinen makale ya da hesap."""
import secrets
import threading
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, event, func, select

from conduit.core.database import get_engine
from conduit.main import app

PASSWORD = "jakejake"
# `before`: yazma henüz yapılmamıştır. `after`: yazılmış ama commit edilmemiştir.
MOMENTS = pytest.mark.parametrize(
    "moment", ["before_cursor_execute", "after_cursor_execute"], ids=["before", "after"]
)
# İstekten önce yazı okuyucunun geçmişinde yoktur ya da vardır.
EXISTING = pytest.mark.parametrize("existing", [False, True], ids=["new-row", "existing-row"])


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
        article = {"title": f"history {suffix}", "description": "d", "body": "b"}
        response = _call("POST", "/api/articles", headers=data["writer"], json={"article": article})
        assert response.status_code == 201
        data["slug"] = response.json()["article"]["slug"]
        data["reader_name"] = usernames[1]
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
    """Geçmiş satırını ilk yazan request'i `release` set edilene kadar bekletir."""
    from conduit.models.reading_history import ReadingHistory

    table = ReadingHistory.__tablename__
    writes = (f"INSERT INTO {table}".upper(), f"UPDATE {table}".upper())
    reached, release = threading.Event(), threading.Event()
    lock = threading.Lock()

    def pause(conn, cursor, statement, parameters, context, executemany):
        if not any(write in statement.upper() for write in writes):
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
    """İlk request geçmişi yazarken ikincisini başlatır; iki response'u döner.

    İkinci request ilkinin kilidini bekleyebilir; bu yüzden ilk request en geç bir saniye sonra devam eder.
    """
    with ThreadPoolExecutor(max_workers=2) as pool:
        with _paused(moment) as (reached, release):
            first = pool.submit(first_request)
            while not reached.is_set() and not first.done():
                reached.wait(0.05)
            assert reached.is_set(), f"geçmiş yazılmadı: {first.result().status_code}"
            second = pool.submit(second_request)
            wait([second], timeout=1)
            release.set()
            return first.result(timeout=30), second.result(timeout=30)


def _read_request(committed):
    return lambda: _call("POST", f"/api/articles/{committed['slug']}/reads", headers=committed["reader"])


def _seed(committed, existing):
    if existing:
        assert _read_request(committed)().status_code == 204


def _reader_id(committed):
    from conduit.models.user import User

    with get_engine().connect() as conn:
        return conn.execute(select(User.id).where(User.username == committed["reader_name"])).scalar_one()


def _rows(reader_id):
    from conduit.models.reading_history import ReadingHistory

    query = select(func.count()).select_from(ReadingHistory).where(ReadingHistory.user_id == reader_id)
    with get_engine().connect() as conn:
        return conn.execute(query).scalar_one()


@MOMENTS
@EXISTING
def test_concurrent_reads_leave_one_history_entry(committed, record_property, moment, existing):
    record_property("wi", "add-reading-history#1.6")
    _seed(committed, existing)

    first, second = _interleave(moment, _read_request(committed), _read_request(committed))

    assert first.status_code == 204
    assert second.status_code == 204
    response = _call("GET", "/api/user/history", headers=committed["reader"])
    assert response.json()["historyCount"] == 1
    assert [item["article"]["slug"] for item in response.json()["history"]] == [committed["slug"]]


@MOMENTS
@EXISTING
def test_article_purged_while_history_is_written_gives_no_server_error(
    committed, record_property, moment, existing
):
    record_property("wi", "add-reading-history#1.6")
    _seed(committed, existing)
    reader_id = _reader_id(committed)

    def delete_and_purge():
        deleted = _call("DELETE", f"/api/articles/{committed['slug']}", headers=committed["writer"])
        assert deleted.status_code == 204
        return _call("DELETE", f"/api/user/deleted-articles/{committed['slug']}", headers=committed["writer"])

    read, purged = _interleave(moment, _read_request(committed), delete_and_purge)

    assert purged.status_code == 204
    assert read.status_code in (204, 404)
    assert _rows(reader_id) == 0


@MOMENTS
@EXISTING
@pytest.mark.parametrize("who", ["reader", "writer"])
def test_account_deleted_while_history_is_written_gives_no_server_error(
    committed, record_property, moment, existing, who
):
    record_property("wi", "add-reading-history#1.6")
    _seed(committed, existing)
    reader_id = _reader_id(committed)

    read, deleted = _interleave(
        moment,
        _read_request(committed),
        lambda: _call("DELETE", "/api/user", headers=committed[who], json={"user": {"password": PASSWORD}}),
    )

    assert deleted.status_code == 204
    assert read.status_code < 500
    assert _rows(reader_id) == 0
