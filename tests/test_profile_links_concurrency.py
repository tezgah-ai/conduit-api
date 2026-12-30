"""Aynı anda gelen adres güncellemeleri ve adres güncellenirken silinen hesap."""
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
# `before`: yazma henüz yapılmamıştır. `after`: yazılmış ama commit edilmemiştir.
MOMENTS = pytest.mark.parametrize(
    "moment", ["before_cursor_execute", "after_cursor_execute"], ids=["before", "after"]
)


def _call(method, path, **kwargs):
    """Her request kendi veritabanı bağlantısını kullanır; sunucu hatası status olarak döner."""
    return TestClient(app, raise_server_exceptions=False).request(method, path, **kwargs)


def _links(*names):
    return [{"name": name, "url": f"https://example.com/{name}"} for name in names]


def _update(headers, links):
    return _call("PUT", "/api/user", headers=headers, json={"user": {"links": links}})


def _delete_account(headers):
    return _call("DELETE", "/api/user", headers=headers, json={"user": {"password": PASSWORD}})


@pytest.fixture
def committed():
    """Gerçekten commit edilen bir kullanıcı. Sonda hesap silinir."""
    username = f"pl-{secrets.token_hex(6)}"
    user = {"username": username, "email": f"{username}@jake.jake", "password": PASSWORD}
    response = _call("POST", "/api/users", json={"user": user})
    assert response.status_code == 201
    headers = {"Authorization": f"Token {response.json()['user']['token']}"}
    try:
        yield username, headers
    finally:
        _delete_account(headers)


@contextmanager
def _paused(moment):
    """İlk yazma cümlesini çalıştıran request'i `release` set edilene kadar bekletir."""
    reached, release = threading.Event(), threading.Event()
    lock = threading.Lock()

    def pause(conn, cursor, statement, parameters, context, executemany):
        if not statement.lstrip().upper().startswith(("INSERT ", "UPDATE ", "DELETE ")):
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
    """İlk request yazarken ikincisini başlatır; iki response'u döner.

    İkinci request ilkinin kilidini bekleyebilir; bu yüzden ilk request en geç bir saniye sonra devam eder.
    """
    with ThreadPoolExecutor(max_workers=2) as pool:
        with _paused(moment) as (reached, release):
            first = pool.submit(first_request)
            while not reached.is_set() and not first.done():
                reached.wait(0.05)
            assert reached.is_set(), f"yazma yapılmadı: {first.result().status_code}"
            second = pool.submit(second_request)
            wait([second], timeout=1)
            release.set()
            return first.result(timeout=30), second.result(timeout=30)


@MOMENTS
@pytest.mark.parametrize("before", [[], ["eski1", "eski2"]], ids=["from-empty", "from-list"])
def test_concurrent_updates_do_not_mix_lists(committed, record_property, moment, before):
    record_property("wi", "add-profile-links#1.3")
    username, headers = committed
    assert _update(headers, _links(*before)).status_code == 200
    first_links, second_links = _links("a", "b", "c"), _links("x", "y", "z")

    responses = _interleave(
        moment, lambda: _update(headers, first_links), lambda: _update(headers, second_links)
    )

    assert [response.status_code for response in responses] == [200, 200], [r.text for r in responses]
    stored = _call("GET", f"/api/profiles/{username}").json()["profile"]["links"]
    assert stored in (first_links, second_links)


@MOMENTS
def test_account_deleted_while_links_are_saved_gives_no_server_error(committed, record_property, moment):
    record_property("wi", "add-profile-links#1.3")
    username, headers = committed

    updated, deleted = _interleave(
        moment, lambda: _update(headers, _links("a", "b")), lambda: _delete_account(headers)
    )

    assert updated.status_code in (200, 401), updated.text
    assert deleted.status_code == 204, deleted.text
    assert _call("GET", f"/api/profiles/{username}").status_code == 404


@MOMENTS
def test_links_saved_while_account_is_deleted_give_no_server_error(committed, record_property, moment):
    record_property("wi", "add-profile-links#1.3")
    username, headers = committed
    assert _update(headers, _links("eski")).status_code == 200

    deleted, updated = _interleave(
        moment, lambda: _delete_account(headers), lambda: _update(headers, _links("a", "b"))
    )

    assert deleted.status_code == 204, deleted.text
    assert updated.status_code in (200, 401), updated.text
    assert _call("GET", f"/api/profiles/{username}").status_code == 404
