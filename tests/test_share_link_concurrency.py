"""Aynı anda gelen link istekleri; link yazılırken gelen silme, yayımlama ve hesap silme."""
import secrets
import threading
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, func, select

from conduit.core.database import get_engine
from conduit.main import app
from conduit.models.article import Article
from conduit.models.user import User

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
    """Gerçekten commit edilen veri: yazar ve taslağı. Sonda hesap silinir."""
    data = {}
    try:
        username = f"share-{secrets.token_hex(6)}"
        user = {"username": username, "email": f"{username}@jake.jake", "password": PASSWORD}
        response = _call("POST", "/api/users", json={"user": user})
        assert response.status_code == 201
        data["headers"] = {"Authorization": f"Token {response.json()['user']['token']}"}
        with get_engine().connect() as conn:
            data["id"] = conn.execute(select(User.id).where(User.username == username)).scalar_one()
        article = {"title": f"taslak {secrets.token_hex(6)}", "description": "d", "body": "b", "draft": True}
        response = _call("POST", "/api/articles", headers=data["headers"], json={"article": article})
        assert response.status_code == 201
        data["article"] = f"/api/articles/{response.json()['article']['slug']}"
        yield data
    finally:
        if "headers" in data:
            _delete_account(data)


def _delete_account(committed):
    return _call("DELETE", "/api/user", headers=committed["headers"], json={"user": {"password": PASSWORD}})


def _share(committed):
    return _call("POST", f"{committed['article']}/share-link", headers=committed["headers"])


def _delete_article(committed):
    return _call("DELETE", committed["article"], headers=committed["headers"])


def _publish(committed):
    return _call("PUT", committed["article"], headers=committed["headers"], json={"article": {"draft": False}})


def _rows(committed):
    from conduit.models.share_link import ShareLink

    query = (
        select(func.count())
        .select_from(ShareLink)
        .join(Article, Article.id == ShareLink.article_id)
        .where(Article.author_id == committed["id"])
    )
    with get_engine().connect() as conn:
        return conn.execute(query).scalar_one()


@contextmanager
def _paused(moment, write):
    """`write` ile başlayan ifadeyi ilk çalıştıran request'i `release` set edilene kadar bekletir."""
    reached, release = threading.Event(), threading.Event()
    lock = threading.Lock()

    def pause(conn, cursor, statement, parameters, context, executemany):
        if not statement.lstrip().upper().startswith(write):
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
            assert reached.is_set(), f"beklenen kayıt yazılmadı: {first.result().status_code}"
            second = pool.submit(second_request)
            wait([second], timeout=1)
            release.set()
            return first.result(timeout=30), second.result(timeout=30)


def _link_write():
    from conduit.models.share_link import ShareLink

    return f"INSERT INTO {ShareLink.__tablename__}".upper()


@MOMENTS
def test_concurrent_link_requests_return_the_same_token(committed, record_property, moment):
    record_property("wi", "add-draft-share-link#1.4")

    first, second = _interleave(moment, _link_write(), lambda: _share(committed), lambda: _share(committed))

    for response in (first, second):
        assert response.status_code == 200, response.text
    assert first.json() == second.json()
    assert _rows(committed) == 1


@MOMENTS
def test_article_deleted_while_link_is_written_gives_no_server_error(committed, record_property, moment):
    record_property("wi", "add-draft-share-link#1.4")

    shared, deleted = _interleave(
        moment, _link_write(), lambda: _share(committed), lambda: _delete_article(committed)
    )

    assert deleted.status_code == 204, deleted.text
    assert shared.status_code in (200, 404), shared.text
    if shared.status_code == 200:
        token = shared.json()["shareLink"]["token"]
        assert _call("GET", f"/api/draft-links/{token}").status_code == 404


@MOMENTS
def test_article_published_while_link_is_written_gives_no_server_error(committed, record_property, moment):
    record_property("wi", "add-draft-share-link#1.4")

    shared, published = _interleave(moment, _link_write(), lambda: _share(committed), lambda: _publish(committed))

    assert published.status_code == 200, published.text
    assert shared.status_code in (200, 422), shared.text


@MOMENTS
def test_account_deleted_while_link_is_written_gives_no_server_error(committed, record_property, moment):
    record_property("wi", "add-draft-share-link#1.4")

    shared, deleted = _interleave(
        moment, _link_write(), lambda: _share(committed), lambda: _delete_account(committed)
    )

    assert deleted.status_code == 204, deleted.text
    assert shared.status_code in (200, 401, 404), shared.text
    assert _rows(committed) == 0


@MOMENTS
def test_link_requested_during_account_deletion_gives_no_server_error(committed, record_property, moment):
    record_property("wi", "add-draft-share-link#1.4")

    deleted, shared = _interleave(
        moment, "DELETE FROM USERS", lambda: _delete_account(committed), lambda: _share(committed)
    )

    assert deleted.status_code == 204, deleted.text
    assert shared.status_code in (200, 401, 404), shared.text
    assert _rows(committed) == 0
