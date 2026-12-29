"""Aynı anda gelen cümle saklama istekleri ve cümle yazılırken silinen makale ya da hesap."""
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
    usernames = (f"hl-w-{suffix}", f"hl-r-{suffix}")
    try:
        data = {"writer": _register(usernames[0]), "reader": _register(usernames[1])}
        article = {"title": f"highlight {suffix}", "description": "d", "body": "b"}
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
    """Cümle satırını ilk yazan request'i `release` set edilene kadar bekletir."""
    from conduit.models.article_highlight import ArticleHighlight

    write = f"INSERT INTO {ArticleHighlight.__tablename__}".upper()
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
    """İlk request cümleyi yazarken ikincisini başlatır; iki response'u döner.

    İkinci request ilkinin kilidini bekleyebilir; bu yüzden ilk request en geç bir saniye sonra devam eder.
    """
    with ThreadPoolExecutor(max_workers=2) as pool:
        with _paused(moment) as (reached, release):
            first = pool.submit(first_request)
            while not reached.is_set() and not first.done():
                reached.wait(0.05)
            assert reached.is_set(), f"cümle yazılmadı: {first.result().status_code}"
            second = pool.submit(second_request)
            wait([second], timeout=1)
            release.set()
            return first.result(timeout=30), second.result(timeout=30)


def _url(committed):
    return f"/api/articles/{committed['slug']}/highlights"


def _post_request(committed, text):
    body = {"highlight": {"text": text, "occurrence": 0}}
    return lambda: _call("POST", _url(committed), headers=committed["reader"], json=body)


def _list(committed):
    response = _call("GET", _url(committed), headers=committed["reader"])
    assert response.status_code == 200
    return response.json()["highlights"]


def _seed(committed, count):
    for number in range(count):
        assert _post_request(committed, f"önceki {number}")().status_code == 201


def _reader_id(committed):
    from conduit.models.user import User

    with get_engine().connect() as conn:
        return conn.execute(select(User.id).where(User.username == committed["reader_name"])).scalar_one()


def _rows(reader_id):
    from conduit.models.article_highlight import ArticleHighlight

    with get_engine().connect() as conn:
        query = select(func.count()).select_from(ArticleHighlight).where(ArticleHighlight.user_id == reader_id)
        return conn.execute(query).scalar_one()


@MOMENTS
@pytest.mark.parametrize("existing", [0, 99], ids=["first", "last-free-place"])
def test_concurrent_same_posts_keep_one_highlight(committed, record_property, moment, existing):
    record_property("wi", "add-article-highlights#1.3")
    _seed(committed, existing)
    request = _post_request(committed, "aynı cümle")

    first, second = _interleave(moment, request, request)

    assert sorted([first.status_code, second.status_code]) == [200, 201]
    assert first.json()["highlight"] == second.json()["highlight"]
    assert _rows(_reader_id(committed)) == existing + 1


@MOMENTS
def test_concurrent_posts_do_not_exceed_the_limit(committed, record_property, moment):
    record_property("wi", "add-article-highlights#1.3")
    _seed(committed, 99)

    responses = _interleave(moment, _post_request(committed, "birinci"), _post_request(committed, "ikinci"))

    assert sorted(response.status_code for response in responses) == [201, 422]
    refused = next(response for response in responses if response.status_code == 422)
    assert refused.json() == {"errors": {"highlights": ["limit reached"]}}
    assert len(_list(committed)) == 100


@MOMENTS
@pytest.mark.parametrize("permanently", [False, True], ids=["trashed", "purged"])
def test_article_deleted_while_highlight_is_written_gives_no_server_error(
    committed, record_property, moment, permanently
):
    record_property("wi", "add-article-highlights#1.3")
    reader_id = _reader_id(committed)

    def delete_article():
        response = _call("DELETE", f"/api/articles/{committed['slug']}", headers=committed["writer"])
        if permanently and response.status_code == 204:
            path = f"/api/user/deleted-articles/{committed['slug']}"
            response = _call("DELETE", path, headers=committed["writer"])
        return response

    written, deleted = _interleave(moment, _post_request(committed, "yeni cümle"), delete_article)

    assert deleted.status_code == 204
    assert written.status_code in (201, 404)
    assert _call("GET", _url(committed), headers=committed["reader"]).status_code == 404
    if permanently:
        assert _rows(reader_id) == 0


@MOMENTS
@pytest.mark.parametrize(("who", "gone"), [("reader", 401), ("writer", 404)])
def test_account_deleted_while_highlight_is_written_gives_no_server_error(
    committed, record_property, moment, who, gone
):
    record_property("wi", "add-article-highlights#1.3")
    reader_id = _reader_id(committed)

    written, deleted = _interleave(
        moment,
        _post_request(committed, "yeni cümle"),
        lambda: _call("DELETE", "/api/user", headers=committed[who], json={"user": {"password": PASSWORD}}),
    )

    assert deleted.status_code == 204
    assert written.status_code in (201, gone)
    assert _rows(reader_id) == 0
