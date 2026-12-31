"""Bildirim tercihleri: migration, User cevapları ve dışa aktarma, `PUT /api/user`, bildirim oluşturma."""
import os
import secrets
import subprocess
import sys
from collections.abc import Iterator
from datetime import datetime, timezone
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect, make_url, text, update

from conduit.core.config import database_url
from conduit.models.article import Article

ROOT = Path(__file__).resolve().parents[1]
# Bildirim tercihlerinden önceki son revision.
BEFORE_PREFERENCES = "0029"
TYPES = ("follow", "comment", "reply", "mention", "favorite", "article", "announcement", "recommendation", "goal")
# `users` tablosundaki tercih sütunları.
COLUMNS = tuple(f"notify_{kind}" for kind in TYPES)
ALL_ON = dict.fromkeys(TYPES, True)
INVALID_PREFERENCES = {"errors": {"notificationPreferences": ["is invalid"]}}
PASSWORD = "jakejake"
FUTURE = "2099-01-15T12:30:00Z"
# Zamanı gelmiş makalenin yayın zamanı.
DUE = datetime(2002, 1, 1, tzinfo=timezone.utc)


@pytest.fixture
def scratch() -> Iterator[tuple[str, str]]:
    """Boş, geçici bir schema'ya bağlanan veritabanı adresi ve schema adı."""
    schema = f"notification_preferences_migration_{secrets.token_hex(4)}"
    admin = create_engine(database_url())
    with admin.begin() as conn:
        conn.execute(text(f"CREATE SCHEMA {schema}"))
    url = make_url(database_url()).update_query_dict({"options": f"-csearch_path={schema}"})
    try:
        yield url.render_as_string(hide_password=False), schema
    finally:
        with admin.begin() as conn:
            conn.execute(text(f"DROP SCHEMA {schema} CASCADE"))
        admin.dispose()


def _upgrade(url: str, revision: str) -> None:
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", revision],
        cwd=ROOT,
        env={**os.environ, "DATABASE_URL": url},
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr


def _insert_user(engine, username):
    """Tercih sütunlarını vermeden kullanıcı ekler."""
    with engine.begin() as conn:
        conn.execute(
            text("INSERT INTO users (username, email, password_hash) VALUES (:username, :email, 'x')"),
            {"username": username, "email": f"{username}@jake.jake"},
        )


def _account(username):
    return {"username": username, "email": f"{username}@jake.jake", "password": PASSWORD}


def _register(client, username):
    """Kullanıcıyı kaydeder ve `Authorization` header'ını döner."""
    response = client.post("/api/users", json={"user": _account(username)})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _people(client, *names):
    return {name: _register(client, name) for name in names}


def _put(client, headers, **user):
    return client.put("/api/user", headers=headers, json={"user": user})


def _set(client, headers, **preferences):
    response = _put(client, headers, notificationPreferences=preferences)
    assert response.status_code == 200, response.text
    return response.json()["user"]


def _current(client, headers):
    response = client.get("/api/user", headers=headers)
    assert response.status_code == 200
    return response.json()["user"]


def _article(client, headers, title="Makale", **fields):
    article = {"title": title, "description": "d", "body": "b", **fields}
    response = client.post("/api/articles", headers=headers, json={"article": article})
    assert response.status_code == 201
    return response.json()["article"]["slug"]


def _comment(client, headers, slug, body="yorum"):
    response = client.post(f"/api/articles/{slug}/comments", headers=headers, json={"comment": {"body": body}})
    assert response.status_code == 201
    return response.json()["comment"]["id"]


def _reply(client, headers, slug, comment_id, body="cevap"):
    path = f"/api/articles/{slug}/comments/{comment_id}/replies"
    response = client.post(path, headers=headers, json={"comment": {"body": body}})
    assert response.status_code == 201, response.text
    return response.json()["comment"]["id"]


def _follow(client, headers, username):
    assert client.post(f"/api/profiles/{username}/follow", headers=headers).status_code == 200


def _follow_series(client, headers, slug):
    assert client.post(f"/api/articles/{slug}/series/follow", headers=headers).status_code == 200


def _favorite(client, headers, slug):
    assert client.post(f"/api/articles/{slug}/favorite", headers=headers).status_code == 200


def _block(client, headers, username):
    assert client.post(f"/api/profiles/{username}/block", headers=headers).status_code == 200


def _notifications(client, headers):
    response = client.get("/api/notifications", headers=headers)
    assert response.status_code == 200
    return response.json()


def _types(client, headers):
    """Kullanıcının bildirim türleri, ada göre sıralı."""
    return sorted(item["type"] for item in _notifications(client, headers)["notifications"])


def _make_due(session, slug):
    """Zamanlanmış makalenin yayın zamanını geçmişe alır; test gerçek zamanı beklemez."""
    before = datetime(1999, 1, 1, tzinfo=timezone.utc)
    values = {"draft": True, "publish_at": DUE, "created_at": before, "updated_at": before}
    session.execute(update(Article).where(Article.slug == slug).values(**values))
    session.commit()


# 1.1: sütunlar ve migration


def test_migration_adds_preferences_enabled_for_existing_and_new_accounts(scratch, record_property):
    record_property("wi", "add-notification-preferences#1.1")
    url, schema = scratch
    _upgrade(url, BEFORE_PREFERENCES)
    engine = create_engine(url)
    try:
        _insert_user(engine, "eski")

        _upgrade(url, "head")

        _insert_user(engine, "yeni")
        columns = {column["name"]: column for column in inspect(engine).get_columns("users", schema=schema)}
        assert set(COLUMNS) <= set(columns)
        with engine.connect() as conn:
            query = text(f"SELECT username, {', '.join(COLUMNS)} FROM users ORDER BY username")
            rows = conn.execute(query).all()
    finally:
        engine.dispose()

    assert [columns[name]["nullable"] for name in COLUMNS] == [False] * len(COLUMNS)
    assert [tuple(row) for row in rows] == [("eski", *[True] * len(COLUMNS)), ("yeni", *[True] * len(COLUMNS))]


# 1.2: User cevapları ve dışa aktarma


def test_every_user_response_has_preferences(client, record_property):
    record_property("wi", "add-notification-preferences#1.2")

    registered = client.post("/api/users", json={"user": _account("jake")})

    assert registered.status_code == 201
    assert registered.json()["user"]["notificationPreferences"] == ALL_ON
    headers = {"Authorization": f"Token {registered.json()['user']['token']}"}
    assert _current(client, headers)["notificationPreferences"] == ALL_ON

    changed = {**ALL_ON, "reply": False}
    assert _set(client, headers, reply=False)["notificationPreferences"] == changed

    credentials = {"email": "jake@jake.jake", "password": PASSWORD}
    logged_in = client.post("/api/users/login", json={"user": credentials})
    assert logged_in.status_code == 200
    assert logged_in.json()["user"]["notificationPreferences"] == changed
    assert _current(client, headers)["notificationPreferences"] == changed


def test_register_ignores_sent_preferences(client, record_property):
    record_property("wi", "add-notification-preferences#1.2")
    account = {**_account("jake"), "notificationPreferences": {"follow": False}}

    response = client.post("/api/users", json={"user": account})

    assert response.status_code == 201
    assert response.json()["user"]["notificationPreferences"] == ALL_ON


@pytest.mark.parametrize("kind", TYPES)
def test_export_has_preferences_at_top_level(client, record_property, kind):
    record_property("wi", "add-notification-preferences#1.2")
    headers = _register(client, "jake")
    _set(client, headers, **{kind: False})

    response = client.get("/api/user/export", headers=headers)

    assert response.status_code == 200
    body = response.json()
    assert body["notificationPreferences"] == {**ALL_ON, kind: False}
    assert "notificationPreferences" not in body["user"]


# 1.3: doğrulama ve güncelleme


def test_put_user_changes_only_sent_types_of_own_account(client, record_property):
    record_property("wi", "add-notification-preferences#1.3")
    people = _people(client, "jake", "veli")

    _set(client, people["jake"], follow=False, article=False)
    _set(client, people["jake"], mention=False)
    _set(client, people["jake"], follow=True)
    _set(client, people["jake"])
    assert _put(client, people["jake"], bio="yeni").status_code == 200

    expected = {**ALL_ON, "article": False, "mention": False}
    assert _current(client, people["jake"])["notificationPreferences"] == expected
    assert _current(client, people["veli"])["notificationPreferences"] == ALL_ON


def test_put_user_ignores_unknown_preference_keys(client, record_property):
    record_property("wi", "add-notification-preferences#1.3")
    headers = _register(client, "jake")

    user = _set(client, headers, push="x", email=None, favorite=False)

    assert user["notificationPreferences"] == {**ALL_ON, "favorite": False}


@pytest.mark.parametrize(
    "value",
    [None, [], [False], "", "x", True, 0, {"follow": None}, {"follow": 0}, {"reply": 1}, {"article": {}},
     {"follow": False, "comment": "false"}],
    ids=["null", "list", "bool-list", "blank", "text", "bool", "number", "null-type", "zero-type", "one-type",
         "object-type", "partly-valid"],
)
def test_put_user_rejects_invalid_preferences_and_changes_nothing(client, record_property, value):
    record_property("wi", "add-notification-preferences#1.3")
    headers = _register(client, "jake")

    response = _put(client, headers, bio="yeni", notificationPreferences=value)

    assert response.status_code == 422
    assert response.json() == INVALID_PREFERENCES
    user = _current(client, headers)
    assert user["bio"] is None
    assert user["notificationPreferences"] == ALL_ON


def test_put_user_with_other_invalid_field_does_not_save_preferences(client, record_property):
    record_property("wi", "add-notification-preferences#1.3")
    headers = _register(client, "jake")

    response = _put(client, headers, email="not-an-email", notificationPreferences={"follow": False})

    assert response.status_code == 422
    assert response.json() == {"errors": {"email": ["is invalid"]}}
    assert _current(client, headers)["notificationPreferences"] == ALL_ON


@pytest.mark.parametrize("before", [True, False], ids=["was-on", "was-off"])
def test_due_article_is_published_with_preference_before_update(client, session, record_property, before):
    record_property("wi", "add-notification-preferences#1.3")
    people = _people(client, "writer", "ali")
    _follow(client, people["ali"], "writer")
    _set(client, people["ali"], article=before)
    slug = _article(client, people["writer"], publishAt=FUTURE)
    _make_due(session, slug)

    # Güncellemeden önce başka bir istek makaleyi yayımlamaz.
    user = _set(client, people["ali"], article=not before)

    assert user["notificationPreferences"]["article"] is (not before)
    assert _types(client, people["ali"]) == (["article"] if before else [])


# 1.4: takip, favori ve yeni makale


def test_disabled_follow_creates_no_notification(client, record_property):
    record_property("wi", "add-notification-preferences#1.4")
    people = _people(client, "ali", "veli")
    _set(client, people["ali"], follow=False)

    _follow(client, people["veli"], "ali")

    assert _types(client, people["ali"]) == []


def test_disabled_favorite_keeps_old_and_does_not_backfill(client, record_property):
    record_property("wi", "add-notification-preferences#1.4")
    people = _people(client, "writer", "ali", "veli", "ayse")
    slug = _article(client, people["writer"])
    _favorite(client, people["ali"], slug)

    _set(client, people["writer"], favorite=False)
    _favorite(client, people["veli"], slug)

    body = _notifications(client, people["writer"])
    assert [item["actor"]["username"] for item in body["notifications"]] == ["ali"]
    assert (body["notificationsCount"], body["unreadCount"]) == (1, 1)

    _set(client, people["writer"], favorite=True)
    _favorite(client, people["ayse"], slug)

    body = _notifications(client, people["writer"])
    assert sorted(item["actor"]["username"] for item in body["notifications"]) == ["ali", "ayse"]


@pytest.mark.parametrize("publishing", ["direct", "draft"])
def test_disabled_article_applies_to_author_and_series_followers(client, record_property, publishing):
    record_property("wi", "add-notification-preferences#1.4")
    people = _people(client, "writer", "author-off", "series-off", "both-off", "author-on", "series-on")
    first = _article(client, people["writer"], "İlk", series="Go")
    for name in ("author-off", "both-off", "author-on"):
        _follow(client, people[name], "writer")
    for name in ("series-off", "both-off", "series-on"):
        _follow_series(client, people[name], first)
    for name in ("author-off", "series-off", "both-off"):
        _set(client, people[name], article=False)

    if publishing == "direct":
        _article(client, people["writer"], "İkinci", series="Go")
    else:
        slug = _article(client, people["writer"], "İkinci", series="Go", draft=True)
        response = client.put(f"/api/articles/{slug}", headers=people["writer"], json={"article": {"draft": False}})
        assert response.status_code == 200

    for name in ("author-off", "series-off", "both-off"):
        assert _types(client, people[name]) == [], name
    for name in ("author-on", "series-on"):
        assert _types(client, people[name]) == ["article"], name


def test_series_follower_with_disabled_article_gets_nothing(client, record_property):
    record_property("wi", "add-notification-preferences#1.6")
    people = _people(client, "writer", "ali")
    first = _article(client, people["writer"], "İlk", series="Go")
    _follow_series(client, people["ali"], first)
    _set(client, people["ali"], article=False)

    _article(client, people["writer"], "İkinci", series="Go")

    assert _types(client, people["ali"]) == []


# 1.5: yorum ve cevap


@pytest.mark.parametrize(
    ("disabled", "body", "expected"),
    [
        (("comment",), "yorum", []),
        (("comment",), "@writer", ["mention"]),
        (("mention",), "@writer", ["comment"]),
        (("comment", "mention"), "@writer", []),
    ],
    ids=["comment-off", "comment-off-mentioned", "mention-off", "both-off"],
)
def test_article_author_gets_first_enabled_type_for_comment(client, record_property, disabled, body, expected):
    record_property("wi", "add-notification-preferences#1.5")
    people = _people(client, "writer", "veli")
    slug = _article(client, people["writer"])
    _set(client, people["writer"], **dict.fromkeys(disabled, False))

    _comment(client, people["veli"], slug, body)

    assert _types(client, people["writer"]) == expected


@pytest.mark.parametrize(
    ("disabled", "body", "expected"),
    [
        (("reply",), "cevap", []),
        (("reply",), "@ali", ["mention"]),
        (("mention",), "@ali", ["reply"]),
        (("reply", "mention"), "@ali", []),
        (("comment",), "@ali", ["reply"]),
    ],
    ids=["reply-off", "reply-off-mentioned", "mention-off", "both-off", "comment-off"],
)
def test_comment_owner_gets_first_enabled_type_for_reply(client, record_property, disabled, body, expected):
    record_property("wi", "add-notification-preferences#1.5")
    people = _people(client, "writer", "ali", "veli")
    slug = _article(client, people["writer"])
    comment = _comment(client, people["ali"], slug)
    _set(client, people["ali"], **dict.fromkeys(disabled, False))

    _reply(client, people["veli"], slug, comment, body)

    assert _types(client, people["ali"]) == expected


@pytest.mark.parametrize(
    ("disabled", "body", "expected"),
    [
        ((), "@writer", ["comment"]),
        (("reply",), "cevap", ["comment"]),
        (("comment",), "cevap", ["reply"]),
        (("comment",), "@writer", ["reply"]),
        (("comment", "reply"), "@writer", ["mention"]),
        (("comment", "reply"), "cevap", []),
        (("comment", "reply", "mention"), "@writer", []),
    ],
    ids=["all-on", "reply-off", "comment-off", "comment-off-mentioned", "mention-left", "not-mentioned", "all-off"],
)
def test_article_author_owning_comment_gets_first_enabled_type_for_reply(
    client, record_property, disabled, body, expected
):
    record_property("wi", "add-notification-preferences#1.6")
    people = _people(client, "writer", "veli")
    slug = _article(client, people["writer"])
    comment = _comment(client, people["writer"], slug)
    _set(client, people["writer"], **dict.fromkeys(disabled, False))

    _reply(client, people["veli"], slug, comment, body)

    assert _types(client, people["writer"]) == expected


def test_users_with_disabled_mention_do_not_count_toward_limit(client, record_property):
    record_property("wi", "add-notification-preferences#1.5")
    names = [f"user{number:02}" for number in range(12)]
    people = _people(client, "writer", "veli", *names)
    slug = _article(client, people["writer"])
    _set(client, people["user00"], mention=False)

    _comment(client, people["veli"], slug, " ".join(f"@{name}" for name in names))

    assert [_types(client, people[name]) for name in names] == [[]] + [["mention"]] * 10 + [[]]


def test_article_author_and_comment_owner_mentions_do_not_count_toward_limit(client, record_property):
    record_property("wi", "add-notification-preferences#1.6")
    names = [f"user{number:02}" for number in range(11)]
    people = _people(client, "writer", "ali", "veli", *names)
    slug = _article(client, people["writer"])
    comment = _comment(client, people["ali"], slug)
    _set(client, people["writer"], comment=False)
    _set(client, people["ali"], reply=False)
    mentions = " ".join(f"@{name}" for name in names)

    _reply(client, people["veli"], slug, comment, f"@writer @ali {mentions}")

    # `writer`daki `comment`, `ali`nin kendi yorumu içindir ve tür kapatılmadan önce oluştu.
    assert _types(client, people["writer"]) == ["comment", "mention"]
    assert _types(client, people["ali"]) == ["mention"]
    assert [_types(client, people[name]) for name in names] == [["mention"]] * 10 + [[]]


# 1.6: engel kuralları


@pytest.mark.parametrize("disabled", ["reply", "comment"])
def test_blocking_is_kept_when_types_are_disabled(client, record_property, disabled):
    record_property("wi", "add-notification-preferences#1.6")
    people = _people(client, "writer", "ali", "veli", "ayse")
    slug = _article(client, people["writer"])
    comment = _comment(client, people["ali"], slug)
    _set(client, people["ali"], **{disabled: False})
    _block(client, people["ali"], "veli")

    _reply(client, people["veli"], slug, comment, "@ali @ayse")

    assert _types(client, people["ali"]) == []
    assert _types(client, people["ayse"]) == ["mention"]
