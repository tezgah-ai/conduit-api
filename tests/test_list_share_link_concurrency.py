"""Aynı anda gelen liste linki istekleri; link yazılırken ya da okunurken gelen liste ve hesap silme."""
import re
import secrets
import threading
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, event, func, select

from conduit.core.database import get_engine
from conduit.main import app
from conduit.models.article import Article
from conduit.models.reading_list import ReadingList, ReadingListItem
from conduit.models.user import User

PASSWORD = "jakejake"
LIST_NOT_FOUND = {"errors": {"list": ["not found"]}}
LINK_NOT_FOUND = {"errors": {"shareLink": ["not found"]}}
# `before`: ifade henüz çalışmamıştır. `after`: çalışmış ama commit edilmemiştir.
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
    """Gerçekten commit edilen veri: bir yazar, bir liste sahibi, bir makale ve onu içeren liste. Sonda silinir."""
    suffix = secrets.token_hex(6)
    usernames = (f"lsl-w-{suffix}", f"lsl-o-{suffix}")
    try:
        data = {"writer": _register(usernames[0]), "owner": _register(usernames[1])}
        article = {"title": f"lsl {suffix}", "description": "d", "body": "b"}
        response = _call("POST", "/api/articles", headers=data["writer"], json={"article": article})
        assert response.status_code == 201
        slug = response.json()["article"]["slug"]
        response = _call("POST", "/api/user/lists", headers=data["owner"], json={"list": {"name": "Tatil"}})
        assert response.status_code == 201
        data["list_id"] = response.json()["list"]["id"]
        response = _call("POST", f"/api/user/lists/{data['list_id']}/articles/{slug}", headers=data["owner"])
        assert response.status_code == 200
        yield data
    finally:
        with get_engine().begin() as conn:
            ids = list(conn.scalars(select(User.id).where(User.username.in_(usernames))))
            conn.execute(delete(Article).where(Article.author_id.in_(ids)))
            conn.execute(delete(User).where(User.id.in_(ids)))


def _share(data):
    return _call("POST", f"/api/user/lists/{data['list_id']}/share-link", headers=data["owner"])


def _delete_list(data):
    return _call("DELETE", f"/api/user/lists/{data['list_id']}", headers=data["owner"])


def _delete_account(data):
    return _call("DELETE", "/api/user", headers=data["owner"], json={"user": {"password": PASSWORD}})


def _read(token):
    return _call("GET", f"/api/shared-lists/{token}")


def _link_table():
    from conduit.models.list_share_link import ListShareLink

    return ListShareLink.__tablename__


def _link_insert():
    return f"INSERT INTO {_link_table()}"


def _rows(data):
    from conduit.models.list_share_link import ListShareLink

    query = select(func.count()).select_from(ListShareLink).where(ListShareLink.list_id == data["list_id"])
    with get_engine().connect() as conn:
        return conn.execute(query).scalar_one()


@contextmanager
def _paused(moment, pattern):
    """`pattern`e uyan ifadeyi ilk çalıştıran request'i `release` set edilene kadar bekletir."""
    expression = re.compile(pattern, re.IGNORECASE | re.DOTALL)
    reached, release = threading.Event(), threading.Event()
    lock = threading.Lock()

    def pause(conn, cursor, statement, parameters, context, executemany):
        if not expression.search(statement):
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


def _interleave(moment, pattern, first_request, second_request):
    """İlk request `pattern` ifadesindeyken ikincisini başlatır; iki response'u döner.

    İkinci request ilkinin kilidini bekleyebilir; bu yüzden ilk request en geç bir saniye sonra devam eder.
    """
    with ThreadPoolExecutor(max_workers=2) as pool:
        with _paused(moment, pattern) as (reached, release):
            first = pool.submit(first_request)
            while not reached.is_set() and not first.done():
                reached.wait(0.05)
            assert reached.is_set(), f"beklenen ifade çalışmadı: {first.result().status_code}"
            second = pool.submit(second_request)
            wait([second], timeout=1)
            release.set()
            return first.result(timeout=30), second.result(timeout=30)


@MOMENTS
def test_concurrent_link_requests_return_the_same_token(committed, record_property, moment):
    record_property("wi", "add-reading-list-share-link#1.4")

    first, second = _interleave(
        moment, _link_insert(), lambda: _share(committed), lambda: _share(committed)
    )

    for response in (first, second):
        assert response.status_code == 200, response.text
    assert first.json() == second.json()
    assert _rows(committed) == 1


@MOMENTS
@pytest.mark.parametrize("deletion", ["list", "account"])
def test_list_deleted_while_link_is_written_gives_no_server_error(committed, record_property, deletion, moment):
    record_property("wi", "add-reading-list-share-link#1.4")
    remove = _delete_list if deletion == "list" else _delete_account

    shared, deleted = _interleave(moment, _link_insert(), lambda: _share(committed), lambda: remove(committed))

    assert deleted.status_code == 204, deleted.text
    assert shared.status_code in (200, 401, 404), shared.text
    if shared.status_code == 200:
        assert _read(shared.json()["shareLink"]["token"]).status_code == 404
    assert _rows(committed) == 0


@MOMENTS
def test_link_requested_while_list_is_being_deleted_gives_no_server_error(committed, record_property, moment):
    record_property("wi", "add-reading-list-share-link#1.4")
    _link_table()

    deleted, shared = _interleave(
        moment,
        rf"^\s*DELETE FROM {ReadingList.__tablename__}\b",
        lambda: _delete_list(committed),
        lambda: _share(committed),
    )

    assert deleted.status_code == 204, deleted.text
    assert shared.status_code in (200, 404), shared.text
    if shared.status_code == 404:
        assert shared.json() == LIST_NOT_FOUND
    assert _rows(committed) == 0


@MOMENTS
@pytest.mark.parametrize("deletion", ["list", "account"])
@pytest.mark.parametrize("point", ["link", "articles"])
def test_list_deleted_while_being_read_gives_no_server_error(committed, record_property, point, deletion, moment):
    record_property("wi", "add-reading-list-share-link#1.4")
    created = _share(committed)
    assert created.status_code == 200, created.text
    token = created.json()["shareLink"]["token"]
    # Okuma, link arandığında ya da listedeki yazılara bakıldığında durdurulur.
    table = _link_table() if point == "link" else ReadingListItem.__tablename__
    remove = _delete_list if deletion == "list" else _delete_account

    read, deleted = _interleave(moment, rf"\b{table}\b", lambda: _read(token), lambda: remove(committed))

    assert deleted.status_code == 204, deleted.text
    assert read.status_code in (200, 404), read.text
    if read.status_code == 404:
        assert read.json() == LINK_NOT_FOUND
    assert _read(token).status_code == 404
