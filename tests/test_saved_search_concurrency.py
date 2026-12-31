"""Kayıtlı aramalara aynı anda gelen istekler: ad tekliği ve 10 sınırı korunur, sunucu hatası dönmez."""
import re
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
URL = "/api/user/saved-searches"
NOT_FOUND = {"errors": {"savedSearch": ["not found"]}}
LIMIT_REACHED = {"errors": {"savedSearches": ["limit reached"]}}
TAKEN = {"errors": {"searchName": ["has already been taken"]}}
# `before`: yazma henüz yapılmamıştır. `after`: yazılmış ama commit edilmemiştir.
MOMENTS = pytest.mark.parametrize(
    "moment", ["before_cursor_execute", "after_cursor_execute"], ids=["before", "after"]
)


def _call(method, path, **kwargs):
    """Her request kendi veritabanı bağlantısını kullanır; sunucu hatası status olarak döner."""
    return TestClient(app, raise_server_exceptions=False).request(method, path, **kwargs)


@pytest.fixture
def committed():
    """Gerçekten commit edilen kullanıcının header'ı. Sonda hesabı silinir."""
    username = f"search-{secrets.token_hex(6)}"
    user = {"username": username, "email": f"{username}@jake.jake", "password": PASSWORD}
    response = _call("POST", "/api/users", json={"user": user})
    assert response.status_code == 201
    headers = {"Authorization": f"Token {response.json()['user']['token']}"}
    try:
        yield headers
    finally:
        _call("DELETE", "/api/user", headers=headers, json={"user": {"password": PASSWORD}})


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


def _table():
    from conduit.models.saved_search import SavedSearch

    return SavedSearch.__tablename__


def _create_request(headers, name):
    body = {"savedSearch": {"name": name, "q": "golang"}}
    return lambda: _call("POST", URL, headers=headers, json=body)


def _create(headers, name):
    response = _create_request(headers, name)()
    assert response.status_code == 201, response.text
    return response.json()["savedSearch"]["id"]


def _rename_request(headers, search_id, name):
    body = {"savedSearch": {"name": name}}
    return lambda: _call("PUT", f"{URL}/{search_id}", headers=headers, json=body)


def _delete_request(headers, search_id):
    return lambda: _call("DELETE", f"{URL}/{search_id}", headers=headers)


def _names(headers):
    response = _call("GET", URL, headers=headers)
    assert response.status_code == 200
    return [item["name"] for item in response.json()["savedSearches"]]


@MOMENTS
def test_concurrent_creates_of_the_same_name_give_201_and_422(committed, record_property, moment):
    record_property("wi", "add-saved-searches#1.3")

    responses = _interleave(
        moment, f"INSERT INTO {_table()}", _create_request(committed, "İş"), _create_request(committed, "iş")
    )

    assert sorted(response.status_code for response in responses) == [201, 422]
    refused = next(response for response in responses if response.status_code == 422)
    assert refused.json() == TAKEN
    assert len(_names(committed)) == 1


@MOMENTS
def test_concurrent_creates_never_exceed_ten_searches(committed, record_property, moment):
    record_property("wi", "add-saved-searches#1.3")
    for number in range(9):
        _create(committed, f"arama {number}")

    responses = _interleave(
        moment,
        f"INSERT INTO {_table()}",
        _create_request(committed, "onuncu"),
        _create_request(committed, "on birinci"),
    )

    assert sorted(response.status_code for response in responses) == [201, 422]
    refused = next(response for response in responses if response.status_code == 422)
    assert refused.json() == LIMIT_REACHED
    assert len(_names(committed)) == 10


@MOMENTS
def test_concurrent_renames_to_the_same_name_give_200_and_422(committed, record_property, moment):
    record_property("wi", "add-saved-searches#1.3")
    first_id, second_id = _create(committed, "Go"), _create(committed, "Rust")

    responses = _interleave(
        moment,
        f"UPDATE {_table()}",
        _rename_request(committed, first_id, "İş"),
        _rename_request(committed, second_id, "iş"),
    )

    assert sorted(response.status_code for response in responses) == [200, 422]
    refused = next(response for response in responses if response.status_code == 422)
    assert refused.json() == TAKEN
    assert len({name for name in _names(committed)} & {"İş", "iş"}) == 1


def test_renaming_a_search_being_deleted_is_not_found(committed, record_property):
    record_property("wi", "add-saved-searches#1.3")
    search_id = _create(committed, "Go")

    deleted, renamed = _interleave(
        "after_cursor_execute",
        f"DELETE FROM {_table()}",
        _delete_request(committed, search_id),
        _rename_request(committed, search_id, "Gopher"),
    )

    assert deleted.status_code == 204
    assert renamed.status_code == 404, renamed.text
    assert renamed.json() == NOT_FOUND
    assert _names(committed) == []


@MOMENTS
def test_search_deleted_while_being_renamed_gives_no_server_error(committed, record_property, moment):
    record_property("wi", "add-saved-searches#1.3")
    search_id = _create(committed, "Go")

    renamed, deleted = _interleave(
        moment,
        f"UPDATE {_table()}",
        _rename_request(committed, search_id, "Gopher"),
        _delete_request(committed, search_id),
    )

    assert deleted.status_code == 204, deleted.text
    assert renamed.status_code in (200, 404), renamed.text
    assert _names(committed) == []


@MOMENTS
def test_concurrent_deletes_give_no_server_error(committed, record_property, moment):
    record_property("wi", "add-saved-searches#1.3")
    request = _delete_request(committed, _create(committed, "Go"))

    responses = _interleave(moment, f"DELETE FROM {_table()}", request, request)

    statuses = [response.status_code for response in responses]
    assert 204 in statuses
    assert set(statuses) <= {204, 404}
    assert _names(committed) == []
