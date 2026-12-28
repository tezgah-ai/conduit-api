"""Yorum gizlenirken ya da yeniden açılırken silinen yorum ya da yorum sahibinin hesabı."""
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
# Tek yorumluk bir gizleme ya da açma bundan çok az ifade çalıştırır.
MAX_STATEMENTS = 40
# `hidden`: yorumun istekten önceki değeri. İstenen değerde olan yorum da denenir.
REQUESTS = pytest.mark.parametrize(
    ("method", "hidden"),
    [("POST", False), ("POST", True), ("DELETE", True), ("DELETE", False)],
    ids=["hide", "hide-hidden", "unhide", "unhide-visible"],
)


def _call(method, path, **kwargs):
    """Her request kendi veritabanı bağlantısını kullanır; sunucu hatası status olarak döner."""
    return TestClient(app, raise_server_exceptions=False).request(method, path, **kwargs)


def _delete_account(headers):
    return _call("DELETE", "/api/user", headers=headers, json={"user": {"password": PASSWORD}})


@contextmanager
def _committed(hidden):
    """Gerçekten commit edilen veri: `writer`ın makalesinde `ali`nin iki yorumu. Sonda hesaplar silinir.

    `hidden` birinci yorumun başlangıç değeridir.
    """
    headers = {}
    try:
        for key in ("writer", "ali"):
            username = f"{key}-{secrets.token_hex(6)}"
            user = {"username": username, "email": f"{username}@jake.jake", "password": PASSWORD}
            response = _call("POST", "/api/users", json={"user": user})
            assert response.status_code == 201
            headers[key] = {"Authorization": f"Token {response.json()['user']['token']}"}
        article = {"title": f"hide {secrets.token_hex(6)}", "description": "d", "body": "b"}
        response = _call("POST", "/api/articles", headers=headers["writer"], json={"article": article})
        assert response.status_code == 201
        comments = f"/api/articles/{response.json()['article']['slug']}/comments"
        ids = []
        for body in ("birinci", "ikinci"):
            response = _call("POST", comments, headers=headers["ali"], json={"comment": {"body": body}})
            assert response.status_code == 201
            ids.append(response.json()["comment"]["id"])
        if hidden:
            assert _call("POST", f"{comments}/{ids[0]}/hide", headers=headers["writer"]).status_code == 200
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


def _request_while(index, request, delete_request):
    """`request` `index`. ifadede beklerken silme request'ini çalıştırır.

    `request` o kadar ifade çalıştırmadan bittiyse silme yapılmaz ve ikinci değer `None` olur.
    Silme, bekleyen request'in kilidini bekleyebilir; bu yüzden request en geç bir saniye sonra devam eder.
    """
    with ThreadPoolExecutor(max_workers=2) as pool:
        with _paused_before(index) as (reached, release):
            first = pool.submit(request)
            while not reached.is_set() and not first.done():
                reached.wait(0.05)
            if not reached.is_set():
                return first.result(), None
            deletion = pool.submit(delete_request)
            wait([deletion], timeout=1)
            release.set()
            return first.result(timeout=30), deletion.result(timeout=30)


def _delete_during_every_statement(method, hidden, delete_request, check_list):
    """Silmeyi gizleme ya da açmanın her SQL ifadesinden önce, her seferinde yeni veriyle dener."""
    for index in range(MAX_STATEMENTS):
        with _committed(hidden) as data:
            path = f"{data['comments']}/{data['first']}/hide"
            response, deletion = _request_while(
                index,
                lambda: _call(method, path, headers=data["headers"]["writer"]),
                lambda: delete_request(data),
            )
            if deletion is None:
                assert response.status_code == 200, response.text
                assert response.json()["comment"]["hidden"] is (method == "POST")
                assert index > 0, "istek hiç SQL ifadesi çalıştırmadı"
                return
            moment = f"silme {index}. ifadeden önce yapıldı"
            assert response.status_code in (200, 404), moment
            if response.status_code == 404:
                assert response.json() == COMMENT_NOT_FOUND, moment
            else:
                assert response.json()["comment"]["id"] == data["first"], moment
            assert deletion.status_code == 204, moment
            listed = _call("GET", data["comments"], headers=data["headers"]["writer"])
            assert listed.status_code == 200, moment
            check_list(data, listed.json()["comments"], moment)
    pytest.fail(f"istek {MAX_STATEMENTS} ifadeden fazlasını çalıştırdı")


@REQUESTS
def test_owner_account_deleted_during_hide_or_unhide_gives_no_server_error(record_property, method, hidden):
    record_property("wi", "fix-concurrent-deletion-errors#1.1")

    def check_list(data, comments, moment):
        assert comments == [], moment

    _delete_during_every_statement(method, hidden, lambda data: _delete_account(data["headers"]["ali"]), check_list)


@REQUESTS
def test_comment_deleted_during_hide_or_unhide_gives_no_server_error(record_property, method, hidden):
    record_property("wi", "fix-concurrent-deletion-errors#1.2")

    def delete_comment(data):
        return _call("DELETE", f"{data['comments']}/{data['first']}", headers=data["headers"]["ali"])

    def check_list(data, comments, moment):
        found = [(comment["id"], comment["body"], comment["hidden"]) for comment in comments]
        assert found == [(data["second"], "ikinci", False)], moment

    _delete_during_every_statement(method, hidden, delete_comment, check_list)
