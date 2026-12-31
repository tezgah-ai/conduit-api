"""Seçim sırasında başka bir seçim, gizleme, yorum silme ya da hesap silme."""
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
COMMENT_NOT_FOUND = {"errors": {"comment": ["not found"]}}
IS_HIDDEN = {"errors": {"comment": ["is hidden"]}}
# Tek bir seçme ya da gizleme isteği bundan çok az ifade çalıştırır.
MAX_STATEMENTS = 60


def _call(method, path, **kwargs):
    """Her request kendi veritabanı bağlantısını kullanır; sunucu hatası status olarak döner."""
    return TestClient(app, raise_server_exceptions=False).request(method, path, **kwargs)


def _delete_account(headers):
    return _call("DELETE", "/api/user", headers=headers, json={"user": {"password": PASSWORD}})


@contextmanager
def _committed():
    """Gerçekten commit edilen veri: `writer`ın makalesinde `ali`nin ve `veli`nin yorumu. Sonda hesaplar silinir."""
    headers = {}
    try:
        for key in ("writer", "ali", "veli"):
            username = f"{key}-{secrets.token_hex(6)}"
            user = {"username": username, "email": f"{username}@jake.jake", "password": PASSWORD}
            response = _call("POST", "/api/users", json={"user": user})
            assert response.status_code == 201
            headers[key] = {"Authorization": f"Token {response.json()['user']['token']}"}
        article = {"title": f"pick {secrets.token_hex(6)}", "description": "d", "body": "b"}
        response = _call("POST", "/api/articles", headers=headers["writer"], json={"article": article})
        assert response.status_code == 201
        comments = f"/api/articles/{response.json()['article']['slug']}/comments"
        ids = []
        for key in ("ali", "veli"):
            response = _call("POST", comments, headers=headers[key], json={"comment": {"body": key}})
            assert response.status_code == 201
            ids.append(response.json()["comment"]["id"])
        yield {"headers": headers, "comments": comments, "first": ids[0], "second": ids[1]}
    finally:
        # Testin sildiği hesap için cevap 401 olur.
        for own in headers.values():
            _delete_account(own)


@contextmanager
def _paused_before(index):
    """`index` sıra numaralı (0'dan) SQL ifadesinden önce, onu çalıştıran request'i bekletir."""
    reached, release = threading.Event(), threading.Event()
    lock = threading.Lock()
    seen = []

    def pause(conn, cursor, statement, parameters, context, executemany):
        with lock:
            if reached.is_set():
                return
            seen.append(statement)
            if len(seen) <= index:
                return
            reached.set()
        release.wait(15)

    engine = get_engine()
    event.listen(engine, "before_cursor_execute", pause)
    try:
        yield reached, release
    finally:
        release.set()
        event.remove(engine, "before_cursor_execute", pause)


def _request_while(index, request, other_request):
    """`request` `index`. ifadede beklerken `other_request`i çalıştırır.

    `request` o kadar ifade çalıştırmadan bittiyse öteki yapılmaz ve ikinci değer `None` olur.
    Öteki, bekleyen request'in kilidini bekleyebilir; bu yüzden request en geç bir saniye sonra devam eder.
    """
    with ThreadPoolExecutor(max_workers=2) as pool:
        with _paused_before(index) as (reached, release):
            first = pool.submit(request)
            while not reached.is_set() and not first.done():
                reached.wait(0.05)
            if not reached.is_set():
                return first.result(), None
            other = pool.submit(other_request)
            wait([other], timeout=1)
            release.set()
            return first.result(timeout=30), other.result(timeout=30)


def _during_every_statement(request, other_request, check):
    """`other_request`i `request`in her SQL ifadesinden önce, her seferinde yeni veriyle dener."""
    for index in range(MAX_STATEMENTS):
        with _committed() as data:
            response, other = _request_while(index, lambda: request(data), lambda: other_request(data))
            if other is None:
                assert response.status_code == 200, response.text
                assert index > 0, "istek hiç SQL ifadesi çalıştırmadı"
                return
            check(data, response, other, f"öteki istek {index}. ifadeden önce yapıldı")
    pytest.fail(f"istek {MAX_STATEMENTS} ifadeden fazlasını çalıştırdı")


def _pick(data, key):
    return _call("POST", f"{data['comments']}/{data[key]}/pick", headers=data["headers"]["writer"])


def _hide(data):
    return _call("POST", f"{data['comments']}/{data['first']}/hide", headers=data["headers"]["writer"])


def _listed(data, moment):
    response = _call("GET", data["comments"], headers=data["headers"]["writer"])
    assert response.status_code == 200, moment
    return {comment["id"]: comment for comment in response.json()["comments"]}


def _pick_count(data, key, moment):
    response = _call("GET", "/api/notifications", headers=data["headers"][key])
    assert response.status_code == 200, moment
    return sum(item["type"] == "pick" for item in response.json()["notifications"])


@pytest.mark.parametrize("other_target", ["first", "second"], ids=["same-comment", "other-comment"])
def test_two_picks_at_once_leave_one_pick(record_property, other_target):
    record_property("wi", "add-featured-comment#1.6")

    def check(data, response, other, moment):
        assert (response.status_code, other.status_code) == (200, 200), moment
        picked = [i for i, comment in _listed(data, moment).items() if comment["picked"]]
        assert len(picked) == 1, moment
        assert picked[0] in (data["first"], data[other_target]), moment
        counts = (_pick_count(data, "ali", moment), _pick_count(data, "veli", moment))
        assert counts == ((1, 0) if picked[0] == data["first"] else (0, 1)), moment

    _during_every_statement(lambda data: _pick(data, "first"), lambda data: _pick(data, other_target), check)


def _check_hidden_is_not_picked(data, picked, hidden, moment):
    assert hidden.status_code == 200, moment
    assert picked.status_code in (200, 422), moment
    if picked.status_code == 422:
        assert picked.json() == IS_HIDDEN, moment
    comment = _listed(data, moment)[data["first"]]
    assert (comment["hidden"], comment["picked"]) == (True, False), moment
    assert _pick_count(data, "ali", moment) == 0, moment


def test_comment_hidden_during_pick_does_not_stay_picked(record_property):
    record_property("wi", "add-featured-comment#1.6")

    def check(data, response, other, moment):
        _check_hidden_is_not_picked(data, response, other, moment)

    _during_every_statement(lambda data: _pick(data, "first"), _hide, check)


def test_comment_picked_during_hide_does_not_stay_picked(record_property):
    record_property("wi", "add-featured-comment#1.6")

    def check(data, response, other, moment):
        _check_hidden_is_not_picked(data, other, response, moment)

    _during_every_statement(_hide, lambda data: _pick(data, "first"), check)


@pytest.mark.parametrize("target", ["comment", "account"])
def test_comment_or_owner_account_deleted_during_pick_gives_no_server_error(record_property, target):
    record_property("wi", "add-featured-comment#1.6")

    def delete(data):
        if target == "account":
            return _delete_account(data["headers"]["ali"])
        return _call("DELETE", f"{data['comments']}/{data['first']}", headers=data["headers"]["ali"])

    def check(data, response, other, moment):
        assert other.status_code == 204, moment
        assert response.status_code in (200, 404), f"{moment}: {response.text}"
        if response.status_code == 404:
            assert response.json() == COMMENT_NOT_FOUND, moment
        listed = _listed(data, moment)
        assert list(listed) == [data["second"]], moment
        assert listed[data["second"]]["picked"] is False, moment
        if target == "comment":
            assert _pick_count(data, "ali", moment) == 0, moment

    _during_every_statement(lambda data: _pick(data, "first"), delete, check)


def test_article_author_account_deleted_during_pick_gives_no_server_error(record_property):
    record_property("wi", "add-featured-comment#1.6")

    def check(data, response, other, moment):
        assert other.status_code == 204, moment
        assert response.status_code in (200, 401, 404), f"{moment}: {response.text}"
        assert _call("GET", data["comments"]).status_code == 404, moment
        assert _pick_count(data, "ali", moment) == 0, moment

    _during_every_statement(
        lambda data: _pick(data, "first"), lambda data: _delete_account(data["headers"]["writer"]), check
    )
