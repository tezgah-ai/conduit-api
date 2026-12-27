"""Cevap yazılırken üst yorumun ya da sahibinin hesabının silinmesi."""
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


def _call(method, path, **kwargs):
    """Her request kendi veritabanı bağlantısını kullanır; sunucu hatası status olarak döner."""
    return TestClient(app, raise_server_exceptions=False).request(method, path, **kwargs)


@pytest.fixture
def committed():
    """Gerçekten commit edilen veri: `writer`ın makalesinde `ali`nin yorumu ve `veli`. Sonda hesaplar silinir."""
    data = {"headers": {}}
    try:
        for key in ("writer", "ali", "veli"):
            username = f"{key}-{secrets.token_hex(6)}"
            user = {"username": username, "email": f"{username}@jake.jake", "password": PASSWORD}
            response = _call("POST", "/api/users", json={"user": user})
            assert response.status_code == 201
            data["headers"][key] = {"Authorization": f"Token {response.json()['user']['token']}"}
        article = {"title": f"reply {secrets.token_hex(6)}", "description": "d", "body": "b"}
        response = _call("POST", "/api/articles", headers=data["headers"]["writer"], json={"article": article})
        assert response.status_code == 201
        data["comments"] = f"/api/articles/{response.json()['article']['slug']}/comments"
        response = _call(
            "POST", data["comments"], headers=data["headers"]["ali"], json={"comment": {"body": "üst"}}
        )
        assert response.status_code == 201
        data["parent"] = response.json()["comment"]["id"]
        yield data
    finally:
        for headers in data["headers"].values():
            _call("DELETE", "/api/user", headers=headers, json={"user": {"password": PASSWORD}})


@contextmanager
def _paused(moment, table):
    """`table` tablosuna ilk `INSERT`i çalıştıran request'i `release` set edilene kadar bekletir."""
    write = f"INSERT INTO {table}".upper()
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


def _interleave(moment, table, first_request, second_request):
    """İlk request yazarken ikincisini başlatır; iki response'u döner.

    İkinci request ilkinin kilidini bekleyebilir; bu yüzden ilk request en geç bir saniye sonra devam eder.
    """
    with ThreadPoolExecutor(max_workers=2) as pool:
        with _paused(moment, table) as (reached, release):
            first = pool.submit(first_request)
            while not reached.is_set() and not first.done():
                reached.wait(0.05)
            assert reached.is_set(), f"{table} tablosuna yazılmadı: {first.result().status_code}"
            second = pool.submit(second_request)
            wait([second], timeout=1)
            release.set()
            return first.result(timeout=30), second.result(timeout=30)


@pytest.mark.parametrize("moment", ["before_cursor_execute", "after_cursor_execute"], ids=["before", "after"])
@pytest.mark.parametrize("table", ["comments", "notifications"])
@pytest.mark.parametrize("target", ["comment", "account"])
def test_parent_deleted_during_reply_gives_no_server_error(committed, record_property, moment, table, target):
    record_property("wi", "add-comment-replies#1.5")
    replies = f"{committed['comments']}/{committed['parent']}/replies"
    headers = committed["headers"]

    def delete_parent():
        if target == "comment":
            return _call("DELETE", f"{committed['comments']}/{committed['parent']}", headers=headers["ali"])
        return _call("DELETE", "/api/user", headers=headers["ali"], json={"user": {"password": PASSWORD}})

    written, deleted = _interleave(
        moment,
        table,
        lambda: _call("POST", replies, headers=headers["veli"], json={"comment": {"body": "cevap"}}),
        delete_parent,
    )

    assert deleted.status_code == 204
    assert written.status_code in (201, 404), written.text
    listed = _call("GET", committed["comments"]).json()["comments"]
    if written.status_code == 201:
        assert [(comment["body"], comment["parentId"]) for comment in listed] == [("cevap", None)]
    else:
        assert written.json() == COMMENT_NOT_FOUND
        assert listed == []
