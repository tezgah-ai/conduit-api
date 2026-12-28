"""Silinen makale: saklama, gizleme, listeleme, geri getirme, kalıcı silme ve 30 günlük süre.

Silinme zamanı `Article.deleted_at` alanındadır; testler 30 gün beklemek yerine bu değeri geçmişe alır.
"""
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import delete, func, select, update

from conduit.models.article import Article, ArticleSlug

PASSWORD = "jakejake"
NOT_FOUND = {"errors": {"article": ["not found"]}}
TOKEN_MISSING = {"errors": {"token": ["is missing"]}}
TOKEN_INVALID = {"errors": {"token": ["is invalid"]}}
EMPTY = {"articles": [], "articlesCount": 0}
FUTURE = "2099-01-15T12:30:00Z"
PAST = datetime(2002, 1, 1, tzinfo=UTC)
KEPT_FOR = timedelta(days=30)
TRASH = "/api/user/deleted-articles"


@pytest.fixture(autouse=True)
def no_articles(session):
    """Veritabanında önceden kalan makaleleri testin transaction'ı içinde kaldırır."""
    session.execute(delete(Article))
    session.commit()


def _register(client, username):
    """Kullanıcıyı kaydeder ve `Authorization` header'ını döner."""
    user = {"username": username, "email": f"{username}@jake.jake", "password": PASSWORD}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _create(client, headers, title="Makale", **fields):
    article = {"title": title, "description": "d", "body": "b", **fields}
    response = client.post("/api/articles", headers=headers, json={"article": article})
    assert response.status_code == 201
    return response.json()["article"]


def _comment(client, headers, slug, body="yorum"):
    response = client.post(f"/api/articles/{slug}/comments", headers=headers, json={"comment": {"body": body}})
    assert response.status_code == 201
    return response.json()["comment"]["id"]


def _get(client, path, headers=None):
    response = client.get(path, headers=headers or {})
    assert response.status_code == 200
    return response.json()


def _read(client, slug, headers=None):
    return _get(client, f"/api/articles/{slug}", headers)["article"]


def _delete(client, headers, slug):
    response = client.delete(f"/api/articles/{slug}", headers=headers)
    assert response.status_code == 204
    assert response.content == b""


def _restore(client, headers, slug):
    return client.post(f"{TRASH}/{slug}/restore", headers=headers)


def _restored(client, headers, slug):
    response = _restore(client, headers, slug)
    assert response.status_code == 200
    return response.json()["article"]


def _purge(client, headers, slug):
    return client.delete(f"{TRASH}/{slug}", headers=headers)


def _trash(client, headers):
    return _get(client, TRASH, headers)


def _trashed_slugs(client, headers):
    return [item["slug"] for item in _trash(client, headers)["articles"]]


def _set_values(session, slug, **values):
    session.execute(update(Article).where(Article.slug == slug).values(**values))
    session.commit()


def _age(session, slug, age):
    """Silinmiş makalenin silinme zamanını `age` kadar geçmişe alır."""
    _set_values(session, slug, deleted_at=datetime.now(UTC) - age)


def _world(client):
    """`writer`ın iki `slug`'lı, sabit, etiketli makalesi ve takipçisi `reader`ın bütün etkileşimleri."""
    writer, reader = _register(client, "writer"), _register(client, "reader")
    assert client.post("/api/profiles/writer/follow", headers=reader).status_code == 200
    old = _create(client, writer, "Ilk ad", tagList=["cop-etiketi"])["slug"]
    renamed = client.put(f"/api/articles/{old}", headers=writer, json={"article": {"title": "Son ad"}})
    assert renamed.status_code == 200
    slug = renamed.json()["article"]["slug"]
    assert client.post(f"/api/articles/{slug}/pin", headers=writer).status_code == 200
    assert client.post(f"/api/articles/{slug}/favorite", headers=reader).status_code == 200
    comment = _comment(client, reader, slug)
    assert client.post(f"/api/articles/{slug}/reads", headers=reader).status_code == 204
    assert client.post(f"/api/articles/{slug}/read-later", headers=reader).status_code == 200
    progress = client.put(f"/api/articles/{slug}/progress", headers=reader, json={"progress": 40})
    assert progress.status_code == 204
    return {"writer": writer, "reader": reader, "old": old, "slug": slug, "comment": comment}


def _snapshot(client, world):
    """Makaleye bağlı, API'den görülen her şey."""
    writer, reader, slug = world["writer"], world["reader"], world["slug"]
    exports = [_get(client, "/api/user/export", headers) for headers in (writer, reader)]
    for export in exports:
        del export["exportedAt"]
    return {
        "article": [_read(client, slug, headers) for headers in (writer, reader)],
        "old": _read(client, world["old"]),
        "comments": _get(client, f"/api/articles/{slug}/comments", reader),
        "reads": _get(client, f"/api/articles/{slug}/reads", writer),
        "list": _get(client, "/api/articles", reader),
        "readLater": _get(client, "/api/user/read-later", reader),
        "tags": _get(client, "/api/tags"),
        "notifications": [_get(client, "/api/notifications", headers) for headers in (writer, reader)],
        "export": exports,
    }


def _article_id(connection, slug):
    return connection.execute(select(ArticleSlug.article_id).where(ArticleSlug.slug == slug)).scalar_one()


def _rows(connection, article_id):
    """Makalenin ve ona bağlı tabloların satır sayıları."""
    from conduit.models.comment import Comment
    from conduit.models.favorite import Favorite
    from conduit.models.notification import Notification
    from conduit.models.pin import Pin
    from conduit.models.read import ArticleRead
    from conduit.models.read_later import ReadLater
    from conduit.models.reading_progress import ReadingProgress

    columns = {
        "articles": Article.id,
        "slugs": ArticleSlug.article_id,
        "comments": Comment.article_id,
        "favorites": Favorite.article_id,
        "notifications": Notification.article_id,
        "pins": Pin.article_id,
        "reads": ArticleRead.article_id,
        "read_later": ReadLater.article_id,
        "progress": ReadingProgress.article_id,
    }
    return {
        name: connection.execute(select(func.count()).where(column == article_id)).scalar_one()
        for name, column in columns.items()
    }


ALL_ROWS = {
    "articles": 1,
    "slugs": 2,
    "comments": 1,
    "favorites": 1,
    # Takipçiye `article`, yazara `favorite` ve `comment`.
    "notifications": 3,
    "pins": 1,
    "reads": 1,
    "read_later": 1,
    "progress": 1,
}
NO_ROWS = dict.fromkeys(ALL_ROWS, 0)


# 1.1: silme satırı saklar


def test_delete_keeps_article_and_related_rows(client, connection, record_property):
    record_property("wi", "add-article-trash#1.1")
    world = _world(client)
    article_id = _article_id(connection, world["slug"])
    assert _rows(connection, article_id) == ALL_ROWS
    deleted_at = select(Article.deleted_at).where(Article.id == article_id)
    assert connection.execute(deleted_at).scalar_one() is None

    _delete(client, world["writer"], world["old"])

    assert _rows(connection, article_id) == ALL_ROWS
    assert connection.execute(deleted_at).scalar_one() is not None


def test_deleted_slugs_stay_reserved(client, record_property):
    record_property("wi", "add-article-trash#1.1")
    world = _world(client)
    _delete(client, world["writer"], world["slug"])
    other = _register(client, "other")

    first = _create(client, other, "Ilk ad")["slug"]
    last = _create(client, other, "Son ad")["slug"]

    assert first != world["old"] and first.startswith("ilk-ad-")
    assert last != world["slug"] and last.startswith("son-ad-")
    assert _restored(client, world["writer"], world["slug"])["slug"] == world["slug"]
    assert _read(client, world["old"])["slug"] == world["slug"]


# 1.2: silinmiş makale hiçbir yerde yoktur


def test_every_article_address_returns_not_found(client, record_property):
    record_property("wi", "add-article-trash#1.2")
    world = _world(client)
    writer, reader, comment = world["writer"], world["reader"], world["comment"]
    before = _snapshot(client, world)
    _delete(client, writer, world["slug"])
    text = {"comment": {"body": "yeni"}}
    calls = [
        ("GET", "", writer, None),
        ("GET", "", reader, None),
        ("GET", "", {}, None),
        ("PUT", "", writer, {"article": {"body": "yeni"}}),
        ("DELETE", "", writer, None),
        ("DELETE", "", reader, None),
        ("GET", "/next", {}, None),
        ("GET", "/reads", writer, None),
        ("POST", "/reads", reader, None),
        ("PUT", "/progress", reader, {"progress": 90}),
        ("POST", "/favorite", reader, None),
        ("DELETE", "/favorite", reader, None),
        ("POST", "/read-later", reader, None),
        ("DELETE", "/read-later", reader, None),
        ("POST", "/pin", writer, None),
        ("DELETE", "/pin", writer, None),
        ("POST", "/comment-lock", writer, None),
        ("DELETE", "/comment-lock", writer, None),
        ("GET", "/comments", writer, None),
        ("GET", "/comments", {}, None),
        ("POST", "/comments", reader, text),
        ("PUT", f"/comments/{comment}", reader, text),
        ("POST", f"/comments/{comment}/replies", writer, text),
        ("POST", f"/comments/{comment}/hide", writer, None),
        ("DELETE", f"/comments/{comment}/hide", writer, None),
        ("DELETE", f"/comments/{comment}", reader, None),
    ]

    for slug in (world["slug"], world["old"]):
        for method, suffix, headers, body in calls:
            response = client.request(method, f"/api/articles/{slug}{suffix}", headers=headers, json=body)
            assert (response.status_code, response.json()) == (404, NOT_FOUND), (method, suffix, slug)

    # Reddedilen istekler hiçbir şeyi değiştirmemiştir.
    _restored(client, writer, world["slug"])
    assert _snapshot(client, world) == before


def test_deleted_article_leaves_lists_tags_and_pin(client, record_property):
    record_property("wi", "add-article-trash#1.2")
    world = _world(client)
    writer, reader = world["writer"], world["reader"]

    _delete(client, writer, world["slug"])

    for query in (
        "",
        "?tag=cop-etiketi",
        "?author=writer",
        "?author=writer&pinnedFirst=true",
        "?favorited=reader",
        "?q=Son",
        "?sort=favorites",
    ):
        assert _get(client, f"/api/articles{query}", reader) == EMPTY, query
    assert _get(client, "/api/articles/feed", reader) == EMPTY
    assert _get(client, "/api/user/read-later", reader) == EMPTY
    assert _get(client, "/api/tags") == {"tags": [], "tagCounts": {}}


def test_deleted_draft_leaves_draft_list(client, record_property):
    record_property("wi", "add-article-trash#1.2")
    writer = _register(client, "writer")
    slug = _create(client, writer, draft=True)["slug"]

    _delete(client, writer, slug)

    assert _get(client, "/api/articles/drafts", writer) == EMPTY
    assert client.get(f"/api/articles/{slug}", headers=writer).status_code == 404
    assert [(item["slug"], item["draft"]) for item in _trash(client, writer)["articles"]] == [(slug, True)]


def test_next_article_skips_deleted_one(client, record_property):
    record_property("wi", "add-article-trash#1.2")
    writer = _register(client, "writer")
    a, b, current = (_create(client, writer, title, tagList=["sira"])["slug"] for title in ("A", "B", "R"))
    path = f"/api/articles/{current}/next"

    _delete(client, writer, b)
    after_one = _get(client, path)["article"]["slug"]
    _delete(client, writer, a)
    after_both = _get(client, path)
    _restored(client, writer, b)

    assert after_one == a
    assert after_both == {"article": None}
    assert _get(client, path)["article"]["slug"] == b


def test_notifications_of_deleted_article_are_hidden_and_not_counted(client, record_property):
    record_property("wi", "add-article-trash#1.2")
    world = _world(client)

    _delete(client, world["writer"], world["slug"])

    writer = _get(client, "/api/notifications", world["writer"])
    assert [item["type"] for item in writer["notifications"]] == ["follow"]
    assert (writer["notificationsCount"], writer["unreadCount"]) == (1, 1)
    assert _get(client, "/api/notifications", world["reader"]) == {
        "notifications": [],
        "notificationsCount": 0,
        "unreadCount": 0,
    }


def test_mark_all_read_leaves_hidden_notifications_unread(client, record_property):
    record_property("wi", "add-article-trash#1.2")
    world = _world(client)
    writer = world["writer"]
    _delete(client, writer, world["slug"])

    assert client.post("/api/notifications/read", headers=writer).status_code == 200
    _restored(client, writer, world["slug"])

    found = _get(client, "/api/notifications", writer)["notifications"]
    assert {item["type"]: item["read"] for item in found} == {"follow": True, "favorite": False, "comment": False}


def test_export_leaves_out_deleted_article(client, record_property):
    record_property("wi", "add-article-trash#1.2")
    world = _world(client)
    _delete(client, world["writer"], world["slug"])

    for headers in (world["writer"], world["reader"]):
        response = client.get("/api/user/export", headers=headers)
        assert response.status_code == 200
        body = response.json()
        for key in ("articles", "comments", "favorites", "readArticles", "readLaterArticles", "readingProgress"):
            assert body[key] == [], key
        assert body["pinnedArticle"] is None
        assert [item["article"] for item in body["notifications"] if item["article"]] == []
        assert world["slug"] not in response.text
        assert "Son ad" not in response.text


# 1.3: zamanlanmış yayın


def _scheduled_and_deleted(client):
    writer, follower = _register(client, "writer"), _register(client, "follower")
    assert client.post("/api/profiles/writer/follow", headers=follower).status_code == 200
    article = _create(client, writer, publishAt=FUTURE)
    _delete(client, writer, article["slug"])
    return writer, follower, article


def test_due_deleted_article_is_neither_published_nor_notified(client, session, record_property):
    record_property("wi", "add-article-trash#1.3")
    writer, follower, article = _scheduled_and_deleted(client)
    _set_values(session, article["slug"], publish_at=PAST)

    assert _get(client, "/api/notifications", follower)["notificationsCount"] == 0
    assert _get(client, "/api/articles") == EMPTY
    assert session.scalar(select(Article.draft).where(Article.slug == article["slug"])) is True

    restored = _restored(client, writer, article["slug"])

    assert (restored["draft"], restored["publishAt"]) == (True, None)
    assert _get(client, "/api/articles") == EMPTY
    assert _get(client, "/api/notifications", follower)["notificationsCount"] == 0


def test_future_schedule_survives_restore_and_still_publishes(client, session, record_property):
    record_property("wi", "add-article-trash#1.3")
    writer, follower, article = _scheduled_and_deleted(client)

    restored = _restored(client, writer, article["slug"])
    _set_values(session, article["slug"], publish_at=PAST)

    assert (restored["draft"], restored["publishAt"]) == (True, article["publishAt"])
    assert _read(client, article["slug"])["draft"] is False
    assert _get(client, "/api/notifications", follower)["notificationsCount"] == 1


# 1.4: silinen yazılar endpoint'leri


def test_trash_list_shows_own_articles_last_deleted_first(client, session, record_property):
    record_property("wi", "add-article-trash#1.4")
    writer, other = _register(client, "writer"), _register(client, "other")
    a = _create(client, writer, "A")["slug"]
    b = _create(client, writer, "B", draft=True)["slug"]
    _create(client, writer, "Silinmeyen")
    c = _create(client, other, "C")["slug"]
    before = datetime.now(UTC) - timedelta(minutes=1)
    for headers, slug in ((writer, a), (writer, b), (other, c)):
        _delete(client, headers, slug)
    after = datetime.now(UTC) + timedelta(minutes=1)

    body = _trash(client, writer)

    assert set(body) == {"articles", "articlesCount"}
    assert body["articlesCount"] == 2
    for item in body["articles"]:
        assert set(item) == {"slug", "title", "draft", "deletedAt", "purgeAt"}
        deleted_at = datetime.fromisoformat(item["deletedAt"])
        assert before <= deleted_at <= after
        assert datetime.fromisoformat(item["purgeAt"]) - deleted_at == KEPT_FOR
    found = {item["slug"]: (item["title"], item["draft"]) for item in body["articles"]}
    assert found == {a: ("A", False), b: ("B", True)}

    # Sıra silinme zamanına göredir, oluşturulma zamanına göre değil.
    _age(session, a, timedelta(days=1))
    _age(session, b, timedelta(days=2))
    assert _trashed_slugs(client, writer) == [a, b]
    _age(session, a, timedelta(days=3))
    assert _trashed_slugs(client, writer) == [b, a]


def test_trash_list_is_not_paginated(client, record_property):
    record_property("wi", "add-article-trash#1.4")
    writer = _register(client, "writer")
    assert _trash(client, writer) == EMPTY
    for number in range(21):
        _delete(client, writer, _create(client, writer, f"Makale {number}")["slug"])

    body = _trash(client, writer)

    assert (len(body["articles"]), body["articlesCount"]) == (21, 21)


def test_restore_brings_back_everything(client, record_property):
    record_property("wi", "add-article-trash#1.4")
    world = _world(client)
    writer = world["writer"]
    before = _snapshot(client, world)
    _delete(client, writer, world["slug"])

    restored = _restored(client, writer, world["slug"])

    assert restored == before["article"][0]
    assert _snapshot(client, world) == before
    assert _trash(client, writer) == EMPTY


def test_restored_article_loses_pin_if_another_was_pinned(client, record_property):
    record_property("wi", "add-article-trash#1.4")
    writer = _register(client, "writer")
    a, b = (_create(client, writer, title)["slug"] for title in ("A", "B"))
    assert client.post(f"/api/articles/{a}/pin", headers=writer).status_code == 200
    _delete(client, writer, a)
    assert client.post(f"/api/articles/{b}/pin", headers=writer).status_code == 200

    restored = _restored(client, writer, a)

    assert restored["pinned"] is False
    assert _read(client, b)["pinned"] is True


@pytest.mark.parametrize("action", [_restore, _purge], ids=["restore", "purge"])
@pytest.mark.parametrize("target", ["others", "not-deleted", "missing", "nul"])
def test_trash_action_on_unavailable_article_is_not_found(client, record_property, action, target):
    record_property("wi", "add-article-trash#1.4")
    writer, other = _register(client, "writer"), _register(client, "other")
    deleted = _create(client, writer, "Silinen")["slug"]
    alive = _create(client, writer, "Duran")["slug"]
    _delete(client, writer, deleted)
    headers, slug = {
        "others": (other, deleted),
        "not-deleted": (writer, alive),
        "missing": (writer, "no-such-article"),
        "nul": (writer, "no%00such"),
    }[target]

    response = action(client, headers, slug)

    assert (response.status_code, response.json()) == (404, NOT_FOUND)
    assert _trashed_slugs(client, writer) == [deleted]
    assert _read(client, alive)["slug"] == alive


def test_second_restore_is_not_found(client, record_property):
    record_property("wi", "add-article-trash#1.4")
    writer = _register(client, "writer")
    slug = _create(client, writer)["slug"]
    _delete(client, writer, slug)
    _restored(client, writer, slug)

    response = _restore(client, writer, slug)

    assert (response.status_code, response.json()) == (404, NOT_FOUND)
    assert _read(client, slug)["slug"] == slug


@pytest.mark.parametrize(
    ("headers", "expected"),
    [({}, TOKEN_MISSING), ({"Authorization": "Token abc.def.ghi"}, TOKEN_INVALID)],
    ids=["no-header", "bad-token"],
)
@pytest.mark.parametrize(
    ("method", "path"),
    [("GET", TRASH), ("POST", f"{TRASH}/{{slug}}/restore"), ("DELETE", f"{TRASH}/{{slug}}")],
    ids=["list", "restore", "purge"],
)
def test_trash_addresses_require_token(client, record_property, method, path, headers, expected):
    record_property("wi", "add-article-trash#1.4")
    writer = _register(client, "writer")
    slug = _create(client, writer)["slug"]
    _delete(client, writer, slug)

    response = client.request(method, path.format(slug=slug), headers=headers)

    assert (response.status_code, response.json()) == (401, expected)
    assert _trashed_slugs(client, writer) == [slug]


def test_purge_removes_article_with_related_rows_and_frees_slugs(client, connection, record_property):
    record_property("wi", "add-article-trash#1.4")
    world = _world(client)
    writer = world["writer"]
    article_id = _article_id(connection, world["slug"])
    _delete(client, writer, world["slug"])

    response = _purge(client, writer, world["slug"])

    assert response.status_code == 204
    assert response.content == b""
    assert _rows(connection, article_id) == NO_ROWS
    assert _trash(client, writer) == EMPTY
    for repeated in (_restore(client, writer, world["slug"]), _purge(client, writer, world["slug"])):
        assert (repeated.status_code, repeated.json()) == (404, NOT_FOUND)
    assert _create(client, writer, "Ilk ad")["slug"] == world["old"]
    assert _create(client, writer, "Son ad")["slug"] == world["slug"]


def test_account_with_deleted_article_can_be_deleted(client, connection, record_property):
    record_property("wi", "add-article-trash#1.4")
    world = _world(client)
    article_id = _article_id(connection, world["slug"])
    _delete(client, world["writer"], world["slug"])

    response = client.request("DELETE", "/api/user", headers=world["writer"], json={"user": {"password": PASSWORD}})

    assert response.status_code == 204
    assert _rows(connection, article_id) == NO_ROWS
    assert _create(client, world["reader"], "Son ad")["slug"] == world["slug"]


# 1.5: 30 günü dolan makale kalıcı silinir


@pytest.mark.parametrize("first_request", ["list", "article", "tags", "trash"])
def test_expired_article_is_purged_before_reading(client, session, connection, record_property, first_request):
    record_property("wi", "add-article-trash#1.5")
    world = _world(client)
    article_id = _article_id(connection, world["slug"])
    _delete(client, world["writer"], world["slug"])
    assert _rows(connection, article_id) == ALL_ROWS
    _age(session, world["slug"], KEPT_FOR + timedelta(minutes=1))

    if first_request == "list":
        _get(client, "/api/articles")
    elif first_request == "article":
        assert client.get("/api/articles/no-such-article").status_code == 404
    elif first_request == "tags":
        _get(client, "/api/tags")
    else:
        assert _trash(client, world["writer"]) == EMPTY

    assert _rows(connection, article_id) == NO_ROWS


# 1.6: saat ileri alınarak 30 günün öncesi ve sonrası


def test_article_can_be_restored_before_thirty_days(client, session, record_property):
    record_property("wi", "add-article-trash#1.6")
    writer = _register(client, "writer")
    slug = _create(client, writer)["slug"]
    _delete(client, writer, slug)
    _age(session, slug, KEPT_FOR - timedelta(minutes=1))

    assert _trashed_slugs(client, writer) == [slug]
    _restored(client, writer, slug)
    assert _read(client, slug)["slug"] == slug

    # Yeniden silmede süre baştan başlar.
    _delete(client, writer, slug)
    (item,) = _trash(client, writer)["articles"]
    assert datetime.fromisoformat(item["purgeAt"]) > datetime.now(UTC) + KEPT_FOR - timedelta(minutes=1)


@pytest.mark.parametrize("action", ["list", "restore", "purge"])
def test_expired_article_is_unavailable(client, session, record_property, action):
    record_property("wi", "add-article-trash#1.6")
    writer = _register(client, "writer")
    expired = _create(client, writer, "Eski")["slug"]
    kept = _create(client, writer, "Yeni")["slug"]
    _delete(client, writer, expired)
    _delete(client, writer, kept)
    _age(session, expired, KEPT_FOR + timedelta(minutes=1))

    if action == "list":
        assert _trashed_slugs(client, writer) == [kept]
    else:
        response = (_restore if action == "restore" else _purge)(client, writer, expired)
        assert (response.status_code, response.json()) == (404, NOT_FOUND)

    assert _trashed_slugs(client, writer) == [kept]
    assert _create(client, writer, "Eski")["slug"] == expired


@pytest.mark.parametrize("how", ["manual", "expired"])
def test_permanent_deletion_removes_reading_progress(client, session, connection, record_property, how):
    record_property("wi", "add-article-trash#1.6")
    world = _world(client)
    article_id = _article_id(connection, world["slug"])
    _delete(client, world["writer"], world["slug"])
    assert _rows(connection, article_id)["progress"] == 1

    if how == "manual":
        assert _purge(client, world["writer"], world["slug"]).status_code == 204
    else:
        _age(session, world["slug"], KEPT_FOR + timedelta(minutes=1))
        _get(client, "/api/articles")

    assert _rows(connection, article_id)["progress"] == 0
