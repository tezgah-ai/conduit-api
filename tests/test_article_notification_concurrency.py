"""`article` bildirimi: transaction bütünlüğü, `slug` çakışması, eşzamanlı okuma, engelleme ve hesap silme."""
import secrets
import threading
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import contextmanager
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, update

from conduit.core.database import get_engine
from conduit.main import app
from conduit.models.article import Article

PASSWORD = "jakejake"
FUTURE = "2099-01-15T12:30:00Z"
# `before`: yazma henüz yapılmamıştır. `after`: yazılmış ama commit edilmemiştir.
MOMENTS = pytest.mark.parametrize(
    "moment", ["before_cursor_execute", "after_cursor_execute"], ids=["before", "after"]
)


def _call(method, path, **kwargs):
    """Her request kendi veritabanı bağlantısını kullanır; sunucu hatası status olarak döner."""
    return TestClient(app, raise_server_exceptions=False).request(method, path, **kwargs)


@pytest.fixture
def committed():
    """Gerçekten commit edilen veri: `writer`, onu takip eden `ali` ve ilgisiz `veli`. Sonda hesaplar silinir."""
    data = {}
    try:
        for key in ("writer", "ali", "veli"):
            username = f"{key}-{secrets.token_hex(6)}"
            user = {"username": username, "email": f"{username}@jake.jake", "password": PASSWORD}
            response = _call("POST", "/api/users", json={"user": user})
            assert response.status_code == 201
            headers = {"Authorization": f"Token {response.json()['user']['token']}"}
            data[key] = {"username": username, "headers": headers}
        path = f"/api/profiles/{data['writer']['username']}/follow"
        assert _call("POST", path, headers=data["ali"]["headers"]).status_code == 200
        yield data
    finally:
        for user in data.values():
            _call("DELETE", "/api/user", headers=user["headers"], json={"user": {"password": PASSWORD}})


def _title():
    return f"bildirim {secrets.token_hex(6)}"


def _post(committed, who, title=None, **fields):
    article = {"title": title or _title(), "description": "d", "body": "b", **fields}
    return _call("POST", "/api/articles", headers=committed[who]["headers"], json={"article": article})


def _create(committed, who="writer", **fields):
    response = _post(committed, who, **fields)
    assert response.status_code == 201
    return response.json()["article"]["slug"]


def _due(committed):
    """`writer`ın yayın zamanı gelmiş ama henüz yayımlanmamış makalesi; `slug`'ını döner."""
    slug = _create(committed, publishAt=FUTURE)
    with get_engine().begin() as conn:
        conn.execute(update(Article).where(Article.slug == slug).values(publish_at=datetime.now(UTC)))
    return slug


def _notifications(committed, who="ali"):
    response = _call("GET", "/api/notifications", headers=committed[who]["headers"])
    assert response.status_code == 200
    return [(item["type"], item["article"] and item["article"]["slug"]) for item in response.json()["notifications"]]


def _published_count(committed):
    response = _call("GET", "/api/articles", params={"author": committed["writer"]["username"]})
    assert response.status_code == 200
    return response.json()["articlesCount"]


def _delete_account(committed, who):
    return _call("DELETE", "/api/user", headers=committed[who]["headers"], json={"user": {"password": PASSWORD}})


@contextmanager
def _paused(moment, matches):
    """`matches` ile eşleşen ilk SQL ifadesini çalıştıran request'i `release` set edilene kadar bekletir."""
    reached, release = threading.Event(), threading.Event()
    lock = threading.Lock()

    def pause(conn, cursor, statement, parameters, context, executemany):
        if not matches(statement.upper()):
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


def _interleave(moment, matches, first_request, second_request):
    """İlk request eşleşen ifadede beklerken ikincisini başlatır; iki response'u döner.

    İkinci request ilkinin kilidini bekleyebilir; bu yüzden ilk request en geç bir saniye sonra devam eder.
    """
    with ThreadPoolExecutor(max_workers=2) as pool:
        with _paused(moment, matches) as (reached, release):
            first = pool.submit(first_request)
            while not reached.is_set() and not first.done():
                reached.wait(0.05)
            assert reached.is_set(), f"beklenen SQL ifadesi çalışmadı: {first.result().status_code}"
            second = pool.submit(second_request)
            wait([second], timeout=1)
            release.set()
            return first.result(timeout=30), second.result(timeout=30)


def _publishes(statement):
    return "UPDATE ARTICLES" in statement


def _notifies(statement):
    return "INSERT INTO NOTIFICATIONS" in statement


def _creates_article(statement):
    return statement.lstrip().startswith("INSERT INTO ARTICLES ")


def _updates_article(statement):
    # Zamanı gelen makaleleri yayımlayan sorgu da `UPDATE articles`tır; makalenin kendi update'i beklenir.
    return statement.lstrip().startswith("UPDATE ARTICLES") and "WHERE ARTICLES.ID" in statement


@contextmanager
def _failing_notification_insert():
    def fail(conn, cursor, statement, parameters, context, executemany):
        if _notifies(statement.upper()):
            raise RuntimeError("bildirim yazılamadı")

    engine = get_engine()
    event.listen(engine, "before_cursor_execute", fail)
    try:
        yield
    finally:
        event.remove(engine, "before_cursor_execute", fail)


# 1.2: aynı transaction ve `slug` çakışması


def test_failed_notification_rolls_back_direct_publish(committed, record_property):
    record_property("wi", "add-new-article-notification#1.2")

    with _failing_notification_insert():
        response = _post(committed, "writer")

    assert response.status_code == 500
    assert _published_count(committed) == 0
    assert _notifications(committed) == []


def test_failed_notification_rolls_back_draft_publish(committed, record_property):
    record_property("wi", "add-new-article-notification#1.2")
    slug = _create(committed, draft=True)
    headers = committed["writer"]["headers"]

    with _failing_notification_insert():
        response = _call("PUT", f"/api/articles/{slug}", headers=headers, json={"article": {"draft": False}})

    assert response.status_code == 500
    assert _call("GET", f"/api/articles/{slug}", headers=headers).json()["article"]["draft"] is True
    assert _notifications(committed) == []


def test_slug_retry_on_direct_publish_notifies_once(committed, record_property):
    record_property("wi", "add-new-article-notification#1.2")
    title = _title()

    created, other = _interleave(
        "before_cursor_execute",
        _creates_article,
        lambda: _post(committed, "writer", title),
        lambda: _post(committed, "veli", title),
    )

    assert created.status_code == 201
    assert other.status_code == 201
    slug = created.json()["article"]["slug"]
    assert slug != other.json()["article"]["slug"]
    assert _notifications(committed) == [("article", slug)]


def test_slug_retry_on_draft_publish_notifies_once(committed, record_property):
    record_property("wi", "add-new-article-notification#1.2")
    draft = _create(committed, draft=True)
    title = _title()

    published, other = _interleave(
        "before_cursor_execute",
        _updates_article,
        lambda: _call(
            "PUT",
            f"/api/articles/{draft}",
            headers=committed["writer"]["headers"],
            json={"article": {"title": title, "draft": False}},
        ),
        lambda: _post(committed, "veli", title),
    )

    assert published.status_code == 200
    assert other.status_code == 201
    slug = published.json()["article"]["slug"]
    assert slug != other.json()["article"]["slug"]
    assert _notifications(committed) == [("article", slug)]


# 1.4: engellemede yayımlama kullanıcı kilidinden önce


@pytest.mark.parametrize("blocker", ["writer", "ali"])
def test_follow_during_block_with_due_article_leaves_no_follow(committed, record_property, blocker):
    """Yayımlamanın commit'i engellemenin kullanıcı kilidini bırakmamalıdır."""
    record_property("wi", "add-new-article-notification#1.4")
    slug = _due(committed)
    blocked = "ali" if blocker == "writer" else "writer"
    writer_path = f"/api/profiles/{committed['writer']['username']}"

    block, follow = _interleave(
        "before_cursor_execute",
        lambda statement: "INSERT INTO BLOCKS" in statement,
        lambda: _call(
            "POST", f"/api/profiles/{committed[blocked]['username']}/block", headers=committed[blocker]["headers"]
        ),
        lambda: _call("POST", f"{writer_path}/follow", headers=committed["ali"]["headers"]),
    )

    assert block.status_code == 200
    assert follow.status_code in (200, 403)
    profile = _call("GET", writer_path, headers=committed["ali"]["headers"]).json()["profile"]
    assert profile["following"] is False
    assert _notifications(committed) == [("article", slug)]


# 1.5: aynı anda gelen okumalar


@MOMENTS
@pytest.mark.parametrize("other_path", ["/api/notifications", "/api/articles"], ids=["notifications", "articles"])
def test_concurrent_reads_create_one_notification(committed, record_property, moment, other_path):
    record_property("wi", "add-new-article-notification#1.5")
    slug = _due(committed)
    headers = committed["ali"]["headers"]

    first, second = _interleave(
        moment,
        _publishes,
        lambda: _call("GET", "/api/notifications", headers=headers),
        lambda: _call("GET", other_path, headers=headers),
    )

    assert first.status_code == 200
    assert second.status_code == 200
    assert _notifications(committed) == [("article", slug)]


# 1.5: yayımlama sırasında hesap silme


@MOMENTS
@pytest.mark.parametrize("matches", [_publishes, _notifies], ids=["publish", "notify"])
@pytest.mark.parametrize("path", ["/api/notifications", "/api/articles"], ids=["notifications", "articles"])
@pytest.mark.parametrize("deleted_user", ["ali", "writer"], ids=["follower", "author"])
def test_account_deleted_during_due_publish_gives_no_server_error(
    committed, record_property, moment, matches, path, deleted_user
):
    record_property("wi", "add-new-article-notification#1.5")
    _due(committed)

    read, deleted = _interleave(
        moment,
        matches,
        lambda: _call("GET", path, headers=committed["veli"]["headers"]),
        lambda: _delete_account(committed, deleted_user),
    )

    assert read.status_code == 200, read.text
    assert deleted.status_code == 204, deleted.text
    if deleted_user == "writer":
        assert _notifications(committed) == []
    else:
        assert _published_count(committed) == 1


@MOMENTS
@pytest.mark.parametrize("way", ["direct", "draft"])
@pytest.mark.parametrize("deleted_user", ["ali", "writer"], ids=["follower", "author"])
def test_account_deleted_during_publish_gives_no_server_error(committed, record_property, moment, way, deleted_user):
    record_property("wi", "add-new-article-notification#1.5")
    if way == "direct":

        def publish():
            return _post(committed, "writer")

    else:
        slug = _create(committed, draft=True)

        def publish():
            headers = committed["writer"]["headers"]
            return _call("PUT", f"/api/articles/{slug}", headers=headers, json={"article": {"draft": False}})

    published, deleted = _interleave(moment, _notifies, publish, lambda: _delete_account(committed, deleted_user))

    assert deleted.status_code == 204, deleted.text
    assert published.status_code < 500, published.text
    if deleted_user == "writer":
        assert _notifications(committed) == []
    else:
        assert published.status_code in (200, 201), published.text
        assert _published_count(committed) == 1
