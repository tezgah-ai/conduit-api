"""Aynı anda gelen tepki istekleri ve tepki yazılırken silinen makale ya da hesap."""
import secrets
import threading
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, select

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
    """Gerçekten commit edilen veri: `writer`ın makalesi ve `veli`. Sonda hesaplar silinir."""
    data = {"headers": {}}
    try:
        for key in ("writer", "veli"):
            username = f"{key}-{secrets.token_hex(6)}"
            user = {"username": username, "email": f"{username}@jake.jake", "password": PASSWORD}
            response = _call("POST", "/api/users", json={"user": user})
            assert response.status_code == 201
            data["headers"][key] = {"Authorization": f"Token {response.json()['user']['token']}"}
        article = {"title": f"reaction {secrets.token_hex(6)}", "description": "d", "body": "b"}
        response = _call("POST", "/api/articles", headers=data["headers"]["writer"], json={"article": article})
        assert response.status_code == 201
        data["slug"] = response.json()["article"]["slug"]
        data["article"] = f"/api/articles/{data['slug']}"
        data["article_id"] = _article_id(data["slug"])
        yield data
    finally:
        for headers in data["headers"].values():
            _call("DELETE", "/api/user", headers=headers, json={"user": {"password": PASSWORD}})


def _article_id(slug):
    from conduit.models.article import Article

    with get_engine().connect() as conn:
        return conn.execute(select(Article.id).where(Article.slug == slug)).scalar_one()


@contextmanager
def _paused(moment):
    """Tepkiyi ilk yazan request'i `release` set edilene kadar bekletir."""
    from conduit.models.article_reaction import ArticleReaction

    write = f"INSERT INTO {ArticleReaction.__tablename__}".upper()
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
    """İlk request tepkiyi yazarken ikincisini başlatır; iki sonucu döner.

    İkinci request ilkinin kilidini bekleyebilir; bu yüzden ilk request en geç bir saniye sonra devam eder.
    """
    with ThreadPoolExecutor(max_workers=2) as pool:
        with _paused(moment) as (reached, release):
            first = pool.submit(first_request)
            while not reached.is_set() and not first.done():
                reached.wait(0.05)
            assert reached.is_set(), f"tepki yazılmadı: {first.result().status_code}"
            second = pool.submit(second_request)
            wait([second], timeout=1)
            release.set()
            return first.result(timeout=30), second.result(timeout=30)


def _put_request(committed, kind="funny"):
    return lambda: _call(
        "PUT",
        f"{committed['article']}/reactions",
        headers=committed["headers"]["veli"],
        json={"reaction": {"type": kind}},
    )


def _rows(committed):
    """Makaledeki tepki kayıtlarının türleri."""
    from conduit.models.article_reaction import ArticleReaction

    query = select(ArticleReaction.type).where(ArticleReaction.article_id == committed["article_id"])
    with get_engine().connect() as conn:
        return list(conn.execute(query).scalars())


@MOMENTS
@pytest.mark.parametrize("other", ["funny", "moved"], ids=["same-type", "other-type"])
def test_concurrent_put_requests_leave_one_row(committed, record_property, moment, other):
    record_property("wi", "add-article-reactions#1.3")

    first, second = _interleave(moment, _put_request(committed, "funny"), _put_request(committed, other))

    for response, kind in ((first, "funny"), (second, other)):
        assert response.status_code == 200, response.text
        assert response.json()["reactions"]["mine"] == kind
        assert sum(response.json()["reactions"]["counts"].values()) == 1
    rows = _rows(committed)
    assert len(rows) == 1
    assert rows[0] in ("funny", other)


@MOMENTS
@pytest.mark.parametrize("permanent", [False, True], ids=["trashed", "purged"])
def test_article_deleted_while_reaction_is_written_gives_no_server_error(committed, record_property, moment, permanent):
    record_property("wi", "add-article-reactions#1.3")
    writer = committed["headers"]["writer"]

    def delete_article():
        response = _call("DELETE", committed["article"], headers=writer)
        if permanent and response.status_code == 204:
            response = _call("DELETE", f"/api/user/deleted-articles/{committed['slug']}", headers=writer)
        return response

    written, deleted = _interleave(moment, _put_request(committed), delete_article)

    assert deleted.status_code == 204, deleted.text
    assert written.status_code in (200, 404), written.text
    assert _call("GET", f"{committed['article']}/reactions").status_code == 404
    if permanent:
        assert _rows(committed) == []


@MOMENTS
@pytest.mark.parametrize(("who", "gone"), [("veli", 401), ("writer", 404)])
def test_account_deleted_while_reaction_is_written_gives_no_server_error(committed, record_property, moment, who, gone):
    record_property("wi", "add-article-reactions#1.3")

    written, deleted = _interleave(
        moment,
        _put_request(committed),
        lambda: _call("DELETE", "/api/user", headers=committed["headers"][who], json={"user": {"password": PASSWORD}}),
    )

    assert deleted.status_code == 204, deleted.text
    assert written.status_code in (200, gone), written.text
    assert _rows(committed) == []
