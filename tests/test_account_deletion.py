"""Hesap silme: `DELETE /api/user`, silme kapsamı, hata cevapları ve aynı anda gelen istekler."""
import secrets
import threading
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, event, or_, select
from sqlalchemy.orm import aliased

from conduit.core.database import get_engine
from conduit.main import app

PASSWORD = "jakejake"
BLANK = {"errors": {"password": ["can't be blank"]}}
INVALID = {"errors": {"password": ["is invalid"]}}
TOKEN_MISSING = {"errors": {"token": ["is missing"]}}
TOKEN_INVALID = {"errors": {"token": ["is invalid"]}}


def _register(client, username="jake", password=PASSWORD):
    """Kullanıcıyı kaydeder ve `Authorization` header'ını döner."""
    user = {"username": username, "email": f"{username}@jake.jake", "password": password}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _article(client, headers, title, **fields):
    article = {"title": title, "description": "d", "body": "b", **fields}
    response = client.post("/api/articles", headers=headers, json={"article": article})
    assert response.status_code == 201
    return response.json()["article"]["slug"]


def _comment(client, headers, slug, body="yorum"):
    response = client.post(f"/api/articles/{slug}/comments", headers=headers, json={"comment": {"body": body}})
    assert response.status_code == 201
    return response.json()["comment"]["id"]


def _follow(client, headers, username):
    assert client.post(f"/api/profiles/{username}/follow", headers=headers).status_code == 200


def _favorite(client, headers, slug):
    assert client.post(f"/api/articles/{slug}/favorite", headers=headers).status_code == 200


def _delete_account(client, headers, password=PASSWORD):
    return client.request("DELETE", "/api/user", headers=headers, json={"user": {"password": password}})


def _login(client, username, password=PASSWORD):
    credentials = {"email": f"{username}@jake.jake", "password": password}
    return client.post("/api/users/login", json={"user": credentials})


# 1.1: endpoint


def test_delete_user_returns_204_and_account_is_gone(client, record_property):
    record_property("wi", "add-account-deletion#1.1")
    headers = _register(client)

    response = _delete_account(client, headers)

    assert response.status_code == 204
    assert response.content == b""
    old_token = client.get("/api/user", headers=headers)
    assert old_token.status_code == 401
    assert old_token.json() == TOKEN_INVALID
    assert _login(client, "jake").status_code == 401
    assert client.get("/api/profiles/jake").status_code == 404


def test_username_and_email_can_be_registered_again(client, record_property):
    record_property("wi", "add-account-deletion#1.1")
    headers = _register(client)
    _article(client, headers, "eski makale")
    assert _delete_account(client, headers).status_code == 204

    _register(client)

    assert client.get("/api/articles?author=jake").json()["articlesCount"] == 0


def test_delete_user_applies_no_length_limit_to_password(client, record_property):
    record_property("wi", "add-account-deletion#1.1")
    password = "p" * 5000
    headers = _register(client, password=password)

    rejected = _delete_account(client, headers, password + "x")
    accepted = _delete_account(client, headers, password)

    assert rejected.status_code == 422
    assert rejected.json() == INVALID
    assert accepted.status_code == 204


@pytest.mark.parametrize(
    ("request_args", "expected"),
    [
        ({}, BLANK),
        ({"json": {}}, BLANK),
        ({"json": []}, BLANK),
        ({"json": {"user": None}}, BLANK),
        ({"json": {"user": 5}}, BLANK),
        ({"json": {"user": {}}}, BLANK),
        ({"json": {"user": {"password": None}}}, BLANK),
        ({"json": {"user": {"password": ""}}}, BLANK),
        ({"json": {"user": {"password": 5}}}, INVALID),
        ({"json": {"user": {"password": 0}}}, INVALID),
        ({"json": {"user": {"password": False}}}, INVALID),
        ({"json": {"user": {"password": [PASSWORD]}}}, INVALID),
        ({"json": {"user": {"password": {}}}}, INVALID),
        ({"json": {"user": {"password": "wrong-password"}}}, INVALID),
        ({"json": {"user": {"password": f" {PASSWORD} "}}}, INVALID),
        ({"json": {"user": {"password": f"{PASSWORD}\x00"}}}, INVALID),
        ({"content": b'{"user": {"password": "\\ud800"}}'}, INVALID),
    ],
    ids=[
        "no-body",
        "empty-object",
        "list-body",
        "null-user",
        "number-user",
        "missing",
        "null",
        "empty",
        "number",
        "zero",
        "false",
        "list",
        "object",
        "wrong",
        "padded",
        "nul",
        "surrogate",
    ],
)
def test_delete_user_rejects_password_and_keeps_account(client, record_property, request_args, expected):
    record_property("wi", "add-account-deletion#1.4")
    headers = _register(client)
    slug = _article(client, headers, "kalan makale")
    send_headers = {**headers, "Content-Type": "application/json"} if "content" in request_args else headers

    response = client.request("DELETE", "/api/user", headers=send_headers, **request_args)

    assert response.status_code == 422
    assert response.json() == expected
    assert client.get("/api/user", headers=headers).status_code == 200
    assert client.get(f"/api/articles/{slug}").status_code == 200


@pytest.mark.parametrize(
    ("headers", "expected"),
    [
        ({}, TOKEN_MISSING),
        ({"Authorization": "Bearer abc"}, TOKEN_MISSING),
        ({"Authorization": "Token abc.def.ghi"}, TOKEN_INVALID),
    ],
    ids=["no-header", "other-scheme", "bad-token"],
)
@pytest.mark.parametrize(
    "request_args", [{}, {"json": {"user": {"password": 5}}}], ids=["no-body", "invalid-password"]
)
def test_delete_user_checks_identity_before_password(client, record_property, headers, expected, request_args):
    record_property("wi", "add-account-deletion#1.1")

    response = client.request("DELETE", "/api/user", headers=headers, **request_args)

    assert response.status_code == 401
    assert response.json() == expected


def test_repeated_delete_returns_token_is_invalid(client, record_property):
    record_property("wi", "add-account-deletion#1.1")
    headers = _register(client)
    assert _delete_account(client, headers).status_code == 204

    response = _delete_account(client, headers)

    assert response.status_code == 401
    assert response.json() == TOKEN_INVALID


# 1.2: silme kapsamı


def _state(connection):
    """Veritabanındaki bütün kayıtlar, id yerine okunabilir değerlerle."""
    from conduit.models.article import Article
    from conduit.models.comment import Comment
    from conduit.models.favorite import Favorite
    from conduit.models.follow import Follow
    from conduit.models.notification import Notification
    from conduit.models.user import User

    first, second = aliased(User), aliased(User)
    queries = {
        "users": select(User.username),
        "articles": select(first.username, Article.slug)
        .select_from(Article)
        .join(first, first.id == Article.author_id),
        "comments": select(first.username, Comment.body)
        .select_from(Comment)
        .join(first, first.id == Comment.author_id),
        "favorites": select(first.username, Article.slug)
        .select_from(Favorite)
        .join(first, first.id == Favorite.user_id)
        .join(Article, Article.id == Favorite.article_id),
        "follows": select(first.username, second.username)
        .select_from(Follow)
        .join(first, first.id == Follow.follower_id)
        .join(second, second.id == Follow.followed_id),
        "notifications": select(first.username, second.username, Notification.type)
        .select_from(Notification)
        .join(first, first.id == Notification.recipient_id)
        .join(second, second.id == Notification.actor_id),
    }
    return {name: sorted(tuple(row) for row in connection.execute(query)) for name, query in queries.items()}


def _populate(client):
    """`victim`, `other` ve `third` ile her tablodan silinecek ve kalacak kayıtlar; `victim`ın header'ını döner."""
    victim, other, third = (_register(client, name) for name in ("victim", "other", "third"))
    published = _article(client, victim, "victim published", tagList=["only-victim"])
    _article(client, victim, "victim draft", draft=True)
    later = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    _article(client, victim, "victim scheduled", publishAt=later)
    kept = _article(client, other, "other article", tagList=["kept"])

    _comment(client, other, published, "other on victim")
    _comment(client, third, published, "third on victim")
    _favorite(client, other, published)
    _favorite(client, victim, published)

    _comment(client, victim, kept, "victim on other")
    hidden = _comment(client, victim, kept, "victim hidden on other")
    assert client.post(f"/api/articles/{kept}/comments/{hidden}/hide", headers=other).status_code == 200
    _comment(client, third, kept, "third on other")
    _favorite(client, victim, kept)
    _favorite(client, third, kept)

    _follow(client, victim, "other")
    _follow(client, other, "victim")
    _follow(client, third, "victim")
    _follow(client, third, "other")
    return victim


def test_delete_user_removes_own_records_and_keeps_others(client, connection, record_property):
    record_property("wi", "add-account-deletion#1.2")
    victim = _populate(client)

    response = _delete_account(client, victim)

    assert response.status_code == 204
    assert _state(connection) == {
        "users": [("other",), ("third",)],
        "articles": [("other", "other-article")],
        "comments": [("third", "third on other")],
        "favorites": [("third", "other-article")],
        "follows": [("third", "other")],
        "notifications": [("other", "third", "comment"), ("other", "third", "favorite"), ("other", "third", "follow")],
    }
    assert client.get("/api/tags").json() == {"tags": ["kept"], "tagCounts": {"kept": 1}}


def test_failed_delete_leaves_every_record(client, connection, record_property):
    """Kullanıcı satırının silinmesi başarısız olursa öteki silmeler de geri alınır (tek transaction)."""
    record_property("wi", "add-account-deletion#1.2")
    victim = _populate(client)
    before = _state(connection)
    failed = []

    class Failure(Exception):
        pass

    def fail(conn, cursor, statement, parameters, context, executemany):
        if "DELETE FROM USERS" in statement.upper():
            failed.append(True)
            raise Failure

    event.listen(connection, "before_cursor_execute", fail)
    try:
        try:
            assert _delete_account(client, victim).status_code >= 500
        except Failure:
            pass
    finally:
        event.remove(connection, "before_cursor_execute", fail)

    assert failed == [True]
    assert _state(connection) == before


# 1.3: aynı anda gelen istekler


def _call(method, path, **kwargs):
    """Her request kendi veritabanı bağlantısını kullanır; sunucu hatası status olarak döner."""
    return TestClient(app, raise_server_exceptions=False).request(method, path, **kwargs)


def _remove_committed(usernames):
    from conduit.models.article import Article
    from conduit.models.comment import Comment
    from conduit.models.favorite import Favorite
    from conduit.models.follow import Follow
    from conduit.models.notification import Notification
    from conduit.models.user import User

    with get_engine().begin() as conn:
        ids = list(conn.scalars(select(User.id).where(User.username.in_(usernames))))
        conn.execute(delete(Notification).where(or_(Notification.recipient_id.in_(ids), Notification.actor_id.in_(ids))))
        conn.execute(delete(Favorite).where(Favorite.user_id.in_(ids)))
        conn.execute(delete(Follow).where(or_(Follow.follower_id.in_(ids), Follow.followed_id.in_(ids))))
        conn.execute(delete(Comment).where(Comment.author_id.in_(ids)))
        conn.execute(delete(Article).where(Article.author_id.in_(ids)))
        conn.execute(delete(User).where(User.id.in_(ids)))


@pytest.fixture
def committed():
    """Gerçekten commit edilen veri: `victim`, `other` ve birer makaleleri. Sonda silinir."""
    suffix = secrets.token_hex(6)
    data = {"victim": f"victim-{suffix}", "other": f"other-{suffix}"}
    client = TestClient(app)
    try:
        for role in ("victim", "other"):
            data[f"{role}_headers"] = _register(client, data[role])
            data[f"{role}_slug"] = _article(client, data[f"{role}_headers"], f"{data[role]} article")
        yield data
    finally:
        _remove_committed([data["victim"], data["other"]])


@contextmanager
def _paused(moment, matches):
    """`matches` ile eşleşen ilk SQL ifadesini çalıştıran request'i `release` set edilene kadar bekletir."""
    reached, release = threading.Event(), threading.Event()
    lock = threading.Lock()

    def pause(conn, cursor, statement, parameters, context, executemany):
        if not matches(statement.lstrip().upper()):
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


def _starts_with(prefix):
    return lambda statement: statement.startswith(prefix)


# Her satır: isteği yapan, method, path, gövde, bekletilen ifade.
WRITES = {
    "follow-of-victim": ("other", "POST", "/api/profiles/{victim}/follow", None, "INSERT INTO FOLLOWS"),
    "follow-by-victim": ("victim", "POST", "/api/profiles/{other}/follow", None, "INSERT INTO FOLLOWS"),
    "favorite-of-victim-article": (
        "other",
        "POST",
        "/api/articles/{victim_slug}/favorite",
        None,
        "INSERT INTO FAVORITES",
    ),
    "favorite-by-victim": ("victim", "POST", "/api/articles/{other_slug}/favorite", None, "INSERT INTO FAVORITES"),
    "comment-on-victim-article": (
        "other",
        "POST",
        "/api/articles/{victim_slug}/comments",
        {"comment": {"body": "x"}},
        "INSERT INTO COMMENTS",
    ),
    "comment-by-victim": (
        "victim",
        "POST",
        "/api/articles/{other_slug}/comments",
        {"comment": {"body": "x"}},
        "INSERT INTO COMMENTS",
    ),
    "article-create-by-victim": (
        "victim",
        "POST",
        "/api/articles",
        {"article": {"title": "yeni", "description": "d", "body": "b"}},
        "INSERT INTO ARTICLES",
    ),
    "article-update-by-victim": (
        "victim",
        "PUT",
        "/api/articles/{victim_slug}",
        {"article": {"title": "yeni"}},
        "UPDATE ARTICLES",
    ),
}


# `before`: yazma henüz yapılmamıştır. `after`: yazılmış ama commit edilmemiştir.
@pytest.mark.parametrize("moment", ["before_cursor_execute", "after_cursor_execute"], ids=["before", "after"])
@pytest.mark.parametrize("write", list(WRITES))
def test_delete_during_concurrent_write_gives_no_server_error(committed, record_property, write, moment):
    record_property("wi", "add-account-deletion#1.3")
    actor, method, path, body, prefix = WRITES[write]

    def matches(statement):
        # Zamanı gelen makaleleri yayımlayan sorgu da `UPDATE articles`tır; makalenin kendi update'i beklenir.
        if prefix.startswith("UPDATE"):
            return statement.startswith(prefix) and "WHERE ARTICLES.ID" in statement
        return statement.startswith(prefix)

    written, deleted = _interleave(
        moment,
        matches,
        lambda: _call(method, path.format(**committed), headers=committed[f"{actor}_headers"], json=body),
        lambda: _delete_account(TestClient(app, raise_server_exceptions=False), committed["victim_headers"]),
    )

    assert deleted.status_code == 204
    assert written.status_code < 500
    assert _call("GET", f"/api/profiles/{committed['victim']}").status_code == 404
    assert _call("GET", f"/api/articles?author={committed['victim']}").json()["articlesCount"] == 0
    assert _call("GET", f"/api/articles/{committed['other_slug']}").status_code == 200


def test_concurrent_second_delete_gives_no_server_error(committed, record_property):
    record_property("wi", "add-account-deletion#1.3")

    def request():
        return _delete_account(TestClient(app, raise_server_exceptions=False), committed["victim_headers"])

    first, second = _interleave("before_cursor_execute", _starts_with("DELETE FROM"), request, request)

    statuses = [first.status_code, second.status_code]
    assert 204 in statuses
    assert set(statuses) <= {204, 401}
    assert _call("GET", f"/api/profiles/{committed['victim']}").status_code == 404
