"""Okuma listelerine aynı anda gelen istekler sunucu hatası döndürmez."""
import re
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
LIST_NOT_FOUND = {"errors": {"list": ["not found"]}}
ARTICLE_NOT_FOUND = {"errors": {"article": ["not found"]}}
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
    usernames = (f"lists-w-{suffix}", f"lists-r-{suffix}")
    try:
        data = {"writer": _register(usernames[0]), "reader": _register(usernames[1])}
        article = {"title": f"lists {suffix}", "description": "d", "body": "b"}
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
def _paused(moment, write):
    """`write` ifadesini (örnek: `INSERT INTO t`) ilk çalıştıran request'i `release` set edilene kadar bekletir."""
    pattern = re.compile(rf"\b{write}\b", re.IGNORECASE)
    reached, release = threading.Event(), threading.Event()
    lock = threading.Lock()

    def pause(conn, cursor, statement, parameters, context, executemany):
        if not pattern.search(statement):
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
    """İlk request `write` ifadesindeyken ikincisini başlatır; iki response'u döner.

    İkinci request ilkinin kilidini bekleyebilir; bu yüzden ilk request en geç bir saniye sonra devam eder.
    """
    with ThreadPoolExecutor(max_workers=2) as pool:
        with _paused(moment, write) as (reached, release):
            first = pool.submit(first_request)
            while not reached.is_set() and not first.done():
                reached.wait(0.05)
            assert reached.is_set(), f"`{write}` çalışmadı: {first.result().status_code}"
            second = pool.submit(second_request)
            wait([second], timeout=1)
            release.set()
            return first.result(timeout=30), second.result(timeout=30)


def _create_request(data, name):
    return lambda: _call("POST", "/api/user/lists", headers=data["reader"], json={"list": {"name": name}})


def _new_list(data):
    response = _create_request(data, "Tatil")()
    assert response.status_code == 201
    return response.json()["list"]["id"]


def _add_request(data, list_id):
    path = f"/api/user/lists/{list_id}/articles/{data['slug']}"
    return lambda: _call("POST", path, headers=data["reader"])


def _lists(data):
    response = _call("GET", "/api/user/lists", headers=data["reader"])
    assert response.status_code == 200
    return response.json()["lists"]


def _list_insert():
    from conduit.models.reading_list import ReadingList

    return f"INSERT INTO {ReadingList.__tablename__}"


def _item_insert():
    from conduit.models.reading_list import ReadingListItem

    return f"INSERT INTO {ReadingListItem.__tablename__}"


@MOMENTS
def test_concurrent_creates_of_the_same_name_give_201_and_422(committed, record_property, moment):
    record_property("wi", "add-reading-lists#1.4")

    responses = _interleave(
        moment, _list_insert(), _create_request(committed, "İş"), _create_request(committed, "iş")
    )

    assert sorted(response.status_code for response in responses) == [201, 422]
    refused = next(response for response in responses if response.status_code == 422)
    assert refused.json() == {"errors": {"name": ["has already been taken"]}}
    assert len(_lists(committed)) == 1


@MOMENTS
def test_concurrent_same_adds_both_succeed_and_add_one_article(committed, record_property, moment):
    record_property("wi", "add-reading-lists#1.4")
    request = _add_request(committed, _new_list(committed))

    first, second = _interleave(moment, _item_insert(), request, request)

    assert (first.status_code, second.status_code) == (200, 200)
    assert [item["articlesCount"] for item in _lists(committed)] == [1]


def test_adding_to_a_list_being_deleted_is_not_found(committed, record_property):
    record_property("wi", "add-reading-lists#1.4")
    from conduit.models.reading_list import ReadingList

    list_id = _new_list(committed)

    deleted, added = _interleave(
        "after_cursor_execute",
        f"DELETE FROM {ReadingList.__tablename__}",
        lambda: _call("DELETE", f"/api/user/lists/{list_id}", headers=committed["reader"]),
        _add_request(committed, list_id),
    )

    assert deleted.status_code == 204
    assert added.status_code == 404
    assert added.json() == LIST_NOT_FOUND


@MOMENTS
def test_list_deleted_while_adding_gives_no_server_error(committed, record_property, moment):
    record_property("wi", "add-reading-lists#1.4")
    list_id = _new_list(committed)

    added, deleted = _interleave(
        moment,
        _item_insert(),
        _add_request(committed, list_id),
        lambda: _call("DELETE", f"/api/user/lists/{list_id}", headers=committed["reader"]),
    )

    assert deleted.status_code == 204
    assert added.status_code in (200, 404)
    assert _lists(committed) == []


def _delete_author(data):
    return lambda: _call("DELETE", "/api/user", headers=data["writer"], json={"user": {"password": PASSWORD}})


def test_adding_an_article_being_permanently_deleted_is_not_found(committed, record_property):
    record_property("wi", "add-reading-lists#1.4")
    list_id = _new_list(committed)

    deleted, added = _interleave(
        "after_cursor_execute", "DELETE FROM users", _delete_author(committed), _add_request(committed, list_id)
    )

    assert deleted.status_code == 204
    assert added.status_code == 404
    assert added.json() == ARTICLE_NOT_FOUND
    assert [item["articlesCount"] for item in _lists(committed)] == [0]


@MOMENTS
@pytest.mark.parametrize("deletion", ["article", "account"])
def test_article_deleted_while_being_added_gives_no_server_error(committed, record_property, deletion, moment):
    record_property("wi", "add-reading-lists#1.4")
    list_id = _new_list(committed)
    delete_article = lambda: _call("DELETE", f"/api/articles/{committed['slug']}", headers=committed["writer"])

    added, deleted = _interleave(
        moment,
        _item_insert(),
        _add_request(committed, list_id),
        delete_article if deletion == "article" else _delete_author(committed),
    )

    assert deleted.status_code == 204
    assert added.status_code in (200, 404)
    assert [item["articlesCount"] for item in _lists(committed)] == [0]
