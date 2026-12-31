"""Yazar gruplarına aynı anda gelen istekler sınırı aşmaz ve sunucu hatası döndürmez."""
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
GROUP_NOT_FOUND = {"errors": {"group": ["not found"]}}
NOT_FOLLOWED = {"errors": {"author": ["is not followed"]}}
LIMIT_REACHED = {"errors": {"groups": ["limit reached (maximum is 10)"]}}
TAKEN = {"errors": {"name": ["has already been taken"]}}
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
    """Gerçekten commit edilen veri: bir okuyucu ve takip ettiği bir yazar. Hesaplar sonda silinir."""
    suffix = secrets.token_hex(6)
    author, reader = f"groups-a-{suffix}", f"groups-r-{suffix}"
    data = {"author": author}
    try:
        data["writer"] = _register(author)
        data["reader"] = _register(reader)
        assert _call("POST", f"/api/profiles/{author}/follow", headers=data["reader"]).status_code == 200
        yield data
    finally:
        for key in ("reader", "writer"):
            if key in data:
                _call("DELETE", "/api/user", headers=data[key], json={"user": {"password": PASSWORD}})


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
    return lambda: _call("POST", "/api/user/groups", headers=data["reader"], json={"group": {"name": name}})


def _new_group(data, name="Yemek"):
    response = _create_request(data, name)()
    assert response.status_code == 201
    return response.json()["group"]["id"]


def _add_request(data, group_id):
    path = f"/api/user/groups/{group_id}/authors/{data['author']}"
    return lambda: _call("POST", path, headers=data["reader"])


def _unfollow_request(data):
    return lambda: _call("DELETE", f"/api/profiles/{data['author']}/follow", headers=data["reader"])


def _delete_request(data, group_id):
    return lambda: _call("DELETE", f"/api/user/groups/{group_id}", headers=data["reader"])


def _groups(data):
    response = _call("GET", "/api/user/groups", headers=data["reader"])
    assert response.status_code == 200
    return response.json()["groups"]


def _group_table():
    from conduit.models.follow_group import FollowGroup

    return FollowGroup.__tablename__


def _member_insert():
    from conduit.models.follow_group import FollowGroupMember

    return f"INSERT INTO {FollowGroupMember.__tablename__}"


@MOMENTS
def test_concurrent_creates_cannot_exceed_ten_groups(committed, record_property, moment):
    record_property("wi", "add-follow-groups#1.6")
    for number in range(9):
        _new_group(committed, f"grup {number}")

    responses = _interleave(
        moment,
        f"INSERT INTO {_group_table()}",
        _create_request(committed, "onuncu"),
        _create_request(committed, "on birinci"),
    )

    assert sorted(response.status_code for response in responses) == [201, 422]
    refused = next(response for response in responses if response.status_code == 422)
    assert refused.json() == LIMIT_REACHED
    assert len(_groups(committed)) == 10


@MOMENTS
def test_concurrent_creates_of_the_same_name_give_201_and_422(committed, record_property, moment):
    record_property("wi", "add-follow-groups#1.2")

    responses = _interleave(
        moment,
        f"INSERT INTO {_group_table()}",
        _create_request(committed, "İş"),
        _create_request(committed, "iş"),
    )

    assert sorted(response.status_code for response in responses) == [201, 422]
    refused = next(response for response in responses if response.status_code == 422)
    assert refused.json() == TAKEN
    assert len(_groups(committed)) == 1


@MOMENTS
def test_concurrent_renames_to_the_same_name_give_200_and_422(committed, record_property, moment):
    record_property("wi", "add-follow-groups#1.2")
    ids = [_new_group(committed, name) for name in ("Yemek", "Spor")]

    def rename(group_id):
        body = {"group": {"name": "Mutfak"}}
        return lambda: _call("PUT", f"/api/user/groups/{group_id}", headers=committed["reader"], json=body)

    responses = _interleave(moment, f"UPDATE {_group_table()}", rename(ids[0]), rename(ids[1]))

    assert sorted(response.status_code for response in responses) == [200, 422]
    refused = next(response for response in responses if response.status_code == 422)
    assert refused.json() == TAKEN


@MOMENTS
def test_concurrent_same_adds_both_succeed_and_add_the_author_once(committed, record_property, moment):
    record_property("wi", "add-follow-groups#1.3")
    request = _add_request(committed, _new_group(committed))

    first, second = _interleave(moment, _member_insert(), request, request)

    assert (first.status_code, second.status_code) == (200, 200)
    assert [group["authors"] for group in _groups(committed)] == [[committed["author"]]]


def test_adding_an_author_being_unfollowed_is_422(committed, record_property):
    record_property("wi", "add-follow-groups#1.6")
    group_id = _new_group(committed)

    unfollowed, added = _interleave(
        "after_cursor_execute", "DELETE FROM follows", _unfollow_request(committed), _add_request(committed, group_id)
    )

    assert unfollowed.status_code == 200
    assert added.status_code == 422
    assert added.json() == NOT_FOLLOWED
    assert [group["authors"] for group in _groups(committed)] == [[]]


@MOMENTS
def test_author_unfollowed_while_being_added_leaves_no_membership(committed, record_property, moment):
    record_property("wi", "add-follow-groups#1.6")
    group_id = _new_group(committed)

    added, unfollowed = _interleave(
        moment, _member_insert(), _add_request(committed, group_id), _unfollow_request(committed)
    )

    assert unfollowed.status_code == 200
    assert added.status_code in (200, 422)
    if added.status_code == 422:
        assert added.json() == NOT_FOLLOWED
    assert [group["authors"] for group in _groups(committed)] == [[]]


def test_adding_to_a_group_being_deleted_is_not_found(committed, record_property):
    record_property("wi", "add-follow-groups#1.6")
    group_id = _new_group(committed)

    deleted, added = _interleave(
        "after_cursor_execute",
        f"DELETE FROM {_group_table()}",
        _delete_request(committed, group_id),
        _add_request(committed, group_id),
    )

    assert deleted.status_code == 204
    assert added.status_code == 404
    assert added.json() == GROUP_NOT_FOUND


@MOMENTS
def test_group_deleted_while_adding_gives_no_server_error(committed, record_property, moment):
    record_property("wi", "add-follow-groups#1.6")
    group_id = _new_group(committed)

    added, deleted = _interleave(
        moment, _member_insert(), _add_request(committed, group_id), _delete_request(committed, group_id)
    )

    assert deleted.status_code == 204
    assert added.status_code in (200, 404)
    if added.status_code == 404:
        assert added.json() == GROUP_NOT_FOUND
    assert _groups(committed) == []
