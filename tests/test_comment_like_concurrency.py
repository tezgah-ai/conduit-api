"""Aynı anda gelen beğeni istekleri ve beğeni yazılırken silinen yorum ya da hesap."""
import secrets
import threading
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, func, select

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
        article = {"title": f"like {secrets.token_hex(6)}", "description": "d", "body": "b"}
        response = _call("POST", "/api/articles", headers=data["headers"]["writer"], json={"article": article})
        assert response.status_code == 201
        data["comments"] = f"/api/articles/{response.json()['article']['slug']}/comments"
        response = _call(
            "POST", data["comments"], headers=data["headers"]["ali"], json={"comment": {"body": "yorum"}}
        )
        assert response.status_code == 201
        data["comment"] = response.json()["comment"]["id"]
        yield data
    finally:
        for headers in data["headers"].values():
            _call("DELETE", "/api/user", headers=headers, json={"user": {"password": PASSWORD}})


@contextmanager
def _paused(moment):
    """Beğeniyi ilk yazan request'i `release` set edilene kadar bekletir."""
    from conduit.models.comment_like import CommentLike

    write = f"INSERT INTO {CommentLike.__tablename__}".upper()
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


def _interleave(moment, first_request, second_request):
    """İlk request beğeniyi yazarken ikincisini başlatır; iki response'u döner.

    İkinci request ilkinin kilidini bekleyebilir; bu yüzden ilk request en geç bir saniye sonra devam eder.
    """
    with ThreadPoolExecutor(max_workers=2) as pool:
        with _paused(moment) as (reached, release):
            first = pool.submit(first_request)
            while not reached.is_set() and not first.done():
                reached.wait(0.05)
            assert reached.is_set(), f"beğeni yazılmadı: {first.result().status_code}"
            second = pool.submit(second_request)
            wait([second], timeout=1)
            release.set()
            return first.result(timeout=30), second.result(timeout=30)


def _like_request(committed):
    path = f"{committed['comments']}/{committed['comment']}/like"
    return lambda: _call("POST", path, headers=committed["headers"]["veli"])


def _like_rows(committed):
    from conduit.models.comment_like import CommentLike

    query = select(func.count()).select_from(CommentLike).where(CommentLike.comment_id == committed["comment"])
    with get_engine().connect() as conn:
        return conn.execute(query).scalar_one()


@MOMENTS
def test_concurrent_like_requests_create_one_row(committed, record_property, moment):
    record_property("wi", "add-comment-likes#1.4")

    first, second = _interleave(moment, _like_request(committed), _like_request(committed))

    for response in (first, second):
        assert response.status_code == 200, response.text
        assert response.json()["comment"]["likesCount"] == 1
        assert response.json()["comment"]["liked"] is True
    assert _like_rows(committed) == 1


@MOMENTS
def test_comment_deleted_while_like_is_written_gives_no_server_error(committed, record_property, moment):
    record_property("wi", "add-comment-likes#1.4")
    path = f"{committed['comments']}/{committed['comment']}"

    written, deleted = _interleave(
        moment,
        _like_request(committed),
        lambda: _call("DELETE", path, headers=committed["headers"]["ali"]),
    )

    assert deleted.status_code == 204
    assert written.status_code in (200, 404), written.text
    assert _call("GET", committed["comments"]).json()["comments"] == []
    assert _like_rows(committed) == 0


@MOMENTS
@pytest.mark.parametrize(("who", "gone"), [("veli", 401), ("ali", 404), ("writer", 404)])
def test_account_deleted_while_like_is_written_gives_no_server_error(committed, record_property, moment, who, gone):
    record_property("wi", "add-comment-likes#1.4")

    written, deleted = _interleave(
        moment,
        _like_request(committed),
        lambda: _call("DELETE", "/api/user", headers=committed["headers"][who], json={"user": {"password": PASSWORD}}),
    )

    assert deleted.status_code == 204, deleted.text
    assert written.status_code in (200, gone), written.text
    assert _like_rows(committed) == 0
