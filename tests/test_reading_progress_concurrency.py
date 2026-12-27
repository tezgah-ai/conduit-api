"""Aynı anda gelen ilerleme istekleri ve ilerleme yazılırken silinen makale ya da hesap."""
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
# İstekten önce kullanıcının satırı yoktur ya da `10` değerindedir.
EXISTING = pytest.mark.parametrize("existing", [None, 10], ids=["new-row", "existing-row"])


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
        article = {"title": f"progress {suffix}", "description": "d", "body": "b"}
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
    """İlerleme satırını ilk yazan request'i `release` set edilene kadar bekletir."""
    from conduit.models.reading_progress import ReadingProgress

    table = ReadingProgress.__tablename__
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
    """İlk request ilerlemeyi yazarken ikincisini başlatır; iki response'u döner.

    İkinci request ilkinin kilidini bekleyebilir; bu yüzden ilk request en geç bir saniye sonra devam eder.
    """
    with ThreadPoolExecutor(max_workers=2) as pool:
        with _paused(moment) as (reached, release):
            first = pool.submit(first_request)
            while not reached.is_set() and not first.done():
                reached.wait(0.05)
            assert reached.is_set(), f"ilerleme yazılmadı: {first.result().status_code}"
            second = pool.submit(second_request)
            wait([second], timeout=1)
            release.set()
            return first.result(timeout=30), second.result(timeout=30)


def _progress_request(committed, value):
    path = f"/api/articles/{committed['slug']}/progress"
    return lambda: _call("PUT", path, headers=committed["reader"], json={"progress": value})


def _seed(committed, existing):
    if existing is not None:
        assert _progress_request(committed, existing)().status_code == 204


@MOMENTS
@EXISTING
@pytest.mark.parametrize(("first_value", "second_value"), [(40, 70), (70, 40)], ids=["rising", "falling"])
def test_concurrent_progress_requests_keep_the_larger_value(
    committed, record_property, moment, existing, first_value, second_value
):
    record_property("wi", "add-reading-progress#1.3")
    _seed(committed, existing)

    first, second = _interleave(
        moment, _progress_request(committed, first_value), _progress_request(committed, second_value)
    )

    assert first.status_code == 204
    assert second.status_code == 204
    response = _call("GET", f"/api/articles/{committed['slug']}", headers=committed["reader"])
    assert response.json()["article"]["readingProgress"] == 70


@MOMENTS
@EXISTING
def test_article_deleted_while_progress_is_written_gives_no_server_error(
    committed, record_property, moment, existing
):
    record_property("wi", "add-reading-progress#1.3")
    _seed(committed, existing)

    written, deleted = _interleave(
        moment,
        _progress_request(committed, 40),
        lambda: _call("DELETE", f"/api/articles/{committed['slug']}", headers=committed["writer"]),
    )

    assert deleted.status_code == 204
    assert written.status_code in (204, 404)
    assert _call("GET", f"/api/articles/{committed['slug']}").status_code == 404


@MOMENTS
@EXISTING
@pytest.mark.parametrize(("who", "gone"), [("reader", 401), ("writer", 404)])
def test_account_deleted_while_progress_is_written_gives_no_server_error(
    committed, record_property, moment, existing, who, gone
):
    record_property("wi", "add-reading-progress#1.3")
    from conduit.models.reading_progress import ReadingProgress
    from conduit.models.user import User

    _seed(committed, existing)
    with get_engine().connect() as conn:
        reader_id = conn.execute(select(User.id).where(User.username == committed["reader_name"])).scalar_one()

    written, deleted = _interleave(
        moment,
        _progress_request(committed, 40),
        lambda: _call("DELETE", "/api/user", headers=committed[who], json={"user": {"password": PASSWORD}}),
    )

    assert deleted.status_code == 204
    assert written.status_code in (204, gone)
    with get_engine().connect() as conn:
        query = select(func.count()).select_from(ReadingProgress).where(ReadingProgress.user_id == reader_id)
        assert conn.execute(query).scalar_one() == 0
