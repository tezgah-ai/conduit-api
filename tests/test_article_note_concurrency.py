"""Aynı anda gelen not istekleri ve not yazılırken silinen makale ya da hesap."""
import secrets
import threading
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, event, func, select

from conduit.core.database import get_engine
from conduit.main import app

PASSWORD = "jakejake"
# `before`: yazma henüz yapılmamıştır. `after`: yazılmış ama commit edilmemiştir.
MOMENTS = pytest.mark.parametrize(
    "moment", ["before_cursor_execute", "after_cursor_execute"], ids=["before", "after"]
)
# İstekten önce kullanıcının notu yoktur ya da vardır.
EXISTING = pytest.mark.parametrize("existing", [None, "eski not"], ids=["new-row", "existing-row"])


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
    usernames = (f"author-{suffix}", f"reader-{suffix}")
    try:
        data = {"writer": _register(usernames[0]), "reader": _register(usernames[1])}
        article = {"title": f"note {suffix}", "description": "d", "body": "b"}
        response = _call("POST", "/api/articles", headers=data["writer"], json={"article": article})
        assert response.status_code == 201
        data["slug"] = response.json()["article"]["slug"]
        data["reader_name"] = usernames[1]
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
def _paused(moment):
    """Not satırını ilk yazan request'i `release` set edilene kadar bekletir."""
    from conduit.models.article_note import ArticleNote

    table = ArticleNote.__tablename__
    writes = (f"INSERT INTO {table}".upper(), f"UPDATE {table}".upper())
    reached, release = threading.Event(), threading.Event()
    lock = threading.Lock()

    def pause(conn, cursor, statement, parameters, context, executemany):
        if not any(write in statement.upper() for write in writes):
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
    """İlk request notu yazarken ikincisini başlatır; iki response'u döner.

    İkinci request ilkinin kilidini bekleyebilir; bu yüzden ilk request en geç bir saniye sonra devam eder.
    """
    with ThreadPoolExecutor(max_workers=2) as pool:
        with _paused(moment) as (reached, release):
            first = pool.submit(first_request)
            while not reached.is_set() and not first.done():
                reached.wait(0.05)
            assert reached.is_set(), f"not yazılmadı: {first.result().status_code}"
            second = pool.submit(second_request)
            wait([second], timeout=1)
            release.set()
            return first.result(timeout=30), second.result(timeout=30)


def _url(committed):
    return f"/api/articles/{committed['slug']}/note"


def _put_request(committed, text):
    return lambda: _call("PUT", _url(committed), headers=committed["reader"], json={"note": {"body": text}})


def _seed(committed, existing):
    if existing is not None:
        assert _put_request(committed, existing)().status_code == 200


def _reader_id(committed):
    from conduit.models.user import User

    with get_engine().connect() as conn:
        return conn.execute(select(User.id).where(User.username == committed["reader_name"])).scalar_one()


def _rows(reader_id):
    from conduit.models.article_note import ArticleNote

    with get_engine().connect() as conn:
        query = select(func.count()).select_from(ArticleNote).where(ArticleNote.user_id == reader_id)
        return conn.execute(query).scalar_one()


@MOMENTS
@EXISTING
def test_concurrent_puts_give_no_server_error_and_keep_one_note(committed, record_property, moment, existing):
    record_property("wi", "add-article-notes#1.3")
    _seed(committed, existing)

    first, second = _interleave(
        moment, _put_request(committed, "birinci not"), _put_request(committed, "ikinci not")
    )

    assert first.status_code == 200
    assert second.status_code == 200
    response = _call("GET", _url(committed), headers=committed["reader"])
    assert response.json()["note"]["body"] in ("birinci not", "ikinci not")
    assert _rows(_reader_id(committed)) == 1


@MOMENTS
@EXISTING
@pytest.mark.parametrize("permanently", [False, True], ids=["trashed", "purged"])
def test_article_deleted_while_note_is_written_gives_no_server_error(
    committed, record_property, moment, existing, permanently
):
    record_property("wi", "add-article-notes#1.3")
    _seed(committed, existing)
    reader_id = _reader_id(committed)

    def delete_article():
        response = _call("DELETE", f"/api/articles/{committed['slug']}", headers=committed["writer"])
        if permanently and response.status_code == 204:
            path = f"/api/user/deleted-articles/{committed['slug']}"
            response = _call("DELETE", path, headers=committed["writer"])
        return response

    written, deleted = _interleave(moment, _put_request(committed, "yeni not"), delete_article)

    assert deleted.status_code == 204
    assert written.status_code in (200, 404)
    assert _call("GET", _url(committed), headers=committed["reader"]).status_code == 404
    if permanently:
        assert _rows(reader_id) == 0


@MOMENTS
@EXISTING
@pytest.mark.parametrize(("who", "gone"), [("reader", 401), ("writer", 404)])
def test_account_deleted_while_note_is_written_gives_no_server_error(
    committed, record_property, moment, existing, who, gone
):
    record_property("wi", "add-article-notes#1.3")
    _seed(committed, existing)
    reader_id = _reader_id(committed)

    written, deleted = _interleave(
        moment,
        _put_request(committed, "yeni not"),
        lambda: _call("DELETE", "/api/user", headers=committed[who], json={"user": {"password": PASSWORD}}),
    )

    assert deleted.status_code == 204
    assert written.status_code in (200, gone)
    assert _rows(reader_id) == 0
