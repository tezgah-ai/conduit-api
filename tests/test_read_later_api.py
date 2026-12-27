"""Okuma listesi: `POST`/`DELETE /api/articles/{slug}/read-later` ve `readLater` alanı."""
import pytest
from sqlalchemy import event

ARTICLE_NOT_FOUND = {"errors": {"article": ["not found"]}}
FUTURE = "2099-01-15T12:30:00Z"
METHODS = pytest.mark.parametrize("method", ["POST", "DELETE"])


def _register(client, username="jake"):
    """Kullanıcıyı kaydeder ve `Authorization` header'ını döner."""
    user = {"username": username, "email": f"{username}@jake.jake", "password": "jakejake"}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _create(client, headers, title="makale", **fields):
    article = {"title": title, "description": "d", "body": "b", **fields}
    response = client.post("/api/articles", headers=headers, json={"article": article})
    assert response.status_code == 201
    return response.json()["article"]


def _read(client, slug, headers=None):
    response = client.get(f"/api/articles/{slug}", headers=headers or {})
    assert response.status_code == 200
    return response.json()["article"]


def _request(client, method, slug, headers):
    return client.request(method, f"/api/articles/{slug}/read-later", headers=headers)


def _article(client, method, path, headers=None, **kwargs):
    """Tek makale döndüren bir isteğin `article` nesnesi."""
    response = client.request(method, path, headers=headers or {}, **kwargs)
    assert response.status_code == 200
    return response.json()["article"]


def _save(client, slug, headers):
    return _article(client, "POST", f"/api/articles/{slug}/read-later", headers)


def _remove(client, slug, headers):
    return _article(client, "DELETE", f"/api/articles/{slug}/read-later", headers)


def _saved_count(client, headers):
    response = client.get("/api/user/read-later", headers=headers)
    assert response.status_code == 200
    return response.json()["articlesCount"]


def _item(client, path, slug, headers=None):
    response = client.get(path, headers=headers or {})
    assert response.status_code == 200
    return next(article for article in response.json()["articles"] if article["slug"] == slug)


# 1.2: endpoint'ler ve kontroller


def test_save_and_remove_return_article_and_change_only_read_later(client, record_property):
    record_property("wi", "add-read-later#1.2")
    writer = _register(client, "writer")
    reader = _register(client)
    fan = _register(client, "fan")
    slug = _create(client, writer)["slug"]
    assert client.post(f"/api/articles/{slug}/favorite", headers=fan).status_code == 200
    before = _read(client, slug, reader)

    saved = _save(client, slug, reader)
    read_saved = _read(client, slug, reader)
    removed = _remove(client, slug, reader)

    assert saved == {**before, "readLater": True}
    assert read_saved == saved
    assert removed == {**before, "readLater": False}
    assert _read(client, slug, reader) == removed


def test_repeated_requests_give_the_same_result(client, record_property):
    record_property("wi", "add-read-later#1.2")
    writer = _register(client, "writer")
    reader = _register(client)
    slug = _create(client, writer)["slug"]

    never_saved = _remove(client, slug, reader)
    saved = [_save(client, slug, reader) for _ in range(2)]
    count_saved = _saved_count(client, reader)
    removed = [_remove(client, slug, reader) for _ in range(2)]

    assert never_saved["readLater"] is False
    assert saved[0] == saved[1] == {**never_saved, "readLater": True}
    assert count_saved == 1
    assert removed == [never_saved, never_saved]
    assert _saved_count(client, reader) == 0


def test_remove_affects_only_own_record_of_that_article(client, record_property):
    record_property("wi", "add-read-later#1.2")
    writer = _register(client, "writer")
    reader = _register(client)
    other = _register(client, "other")
    first = _create(client, writer, "A")["slug"]
    second = _create(client, writer, "B")["slug"]
    _save(client, first, reader)
    _save(client, second, reader)
    _save(client, first, other)

    _remove(client, first, reader)

    assert _read(client, first, reader)["readLater"] is False
    assert _read(client, second, reader)["readLater"] is True
    assert _read(client, first, other)["readLater"] is True


def test_saving_does_not_notify_the_author(client, record_property):
    record_property("wi", "add-read-later#1.2")
    writer = _register(client, "writer")
    reader = _register(client)
    slug = _create(client, writer)["slug"]

    _save(client, slug, reader)

    response = client.get("/api/notifications", headers=writer)
    assert response.status_code == 200
    assert response.json()["notificationsCount"] == 0


@METHODS
@pytest.mark.parametrize(
    ("headers", "message"),
    [({}, "is missing"), ({"Authorization": "Token abc.def.ghi"}, "is invalid")],
    ids=["no-header", "bad-token"],
)
@pytest.mark.parametrize("target", ["published", "draft", "missing"])
def test_read_later_checks_identity_first(client, record_property, method, headers, message, target):
    record_property("wi", "add-read-later#1.2")
    writer = _register(client, "writer")
    published = _create(client, writer)["slug"]
    draft = _create(client, writer, draft=True)["slug"]
    slug = {"published": published, "draft": draft, "missing": "no-such-article"}[target]

    response = _request(client, method, slug, headers)

    assert response.status_code == 401
    assert response.json() == {"errors": {"token": [message]}}


@METHODS
@pytest.mark.parametrize("requester", ["writer", "reader"])
@pytest.mark.parametrize(
    "changes",
    [None, {"draft": True}, {"publishAt": FUTURE}],
    ids=["missing", "draft", "scheduled"],
)
def test_read_later_of_unpublished_article_returns_not_found(client, record_property, method, requester, changes):
    record_property("wi", "add-read-later#1.2")
    headers = {"writer": _register(client, "writer"), "reader": _register(client)}
    slug = "no-such-article" if changes is None else _create(client, headers["writer"], **changes)["slug"]

    response = _request(client, method, slug, headers[requester])

    assert response.status_code == 404
    assert response.json() == ARTICLE_NOT_FOUND


# 1.4: `readLater` alanı


@pytest.mark.parametrize("saved", [True, False], ids=["saved", "not-saved"])
def test_every_article_response_has_read_later(client, record_property, saved):
    record_property("wi", "add-read-later#1.4")
    writer = _register(client, "writer")
    reader = _register(client)
    assert client.post("/api/profiles/writer/follow", headers=reader).status_code == 200
    slug = _create(client, writer, tagList=["later-tag"])["slug"]
    if saved:
        _save(client, slug, reader)
    path = f"/api/articles/{slug}"

    read = _read(client, slug, reader)
    favorited = _article(client, "POST", f"{path}/favorite", reader)
    listed = _item(client, "/api/articles", slug, reader)
    tagged = _item(client, "/api/articles?tag=later-tag", slug, reader)
    by_author = _item(client, "/api/articles?author=writer", slug, reader)
    by_favorite = _item(client, "/api/articles?favorited=jake", slug, reader)
    feed = _item(client, "/api/articles/feed", slug, reader)
    unfavorited = _article(client, "DELETE", f"{path}/favorite", reader)

    for article in (read, favorited, listed, tagged, by_author, by_favorite, feed, unfavorited):
        assert article["readLater"] is saved


def test_author_responses_carry_the_authors_own_read_later(client, record_property):
    record_property("wi", "add-read-later#1.4")
    writer = _register(client, "writer")
    reader = _register(client)
    created = _create(client, writer)
    draft = _create(client, writer, "taslak", draft=True)
    slug = created["slug"]
    path = f"/api/articles/{slug}"
    _save(client, slug, reader)

    drafts = _item(client, "/api/articles/drafts", draft["slug"], writer)
    # Okuyucunun kaydı yazarın cevaplarını etkilemez.
    before = [
        _article(client, "PUT", path, writer, json={"article": {"body": "yeni"}}),
        _article(client, "POST", f"{path}/comment-lock", writer),
        _article(client, "DELETE", f"{path}/comment-lock", writer),
        _article(client, "POST", f"{path}/pin", writer),
        _article(client, "DELETE", f"{path}/pin", writer),
    ]
    _save(client, slug, writer)
    after = [
        _article(client, "PUT", path, writer, json={"article": {"body": "daha yeni"}}),
        _article(client, "POST", f"{path}/comment-lock", writer),
        _article(client, "DELETE", f"{path}/comment-lock", writer),
        _article(client, "POST", f"{path}/pin", writer),
        _article(client, "DELETE", f"{path}/pin", writer),
    ]

    assert created["readLater"] is False
    assert draft["readLater"] is False
    assert drafts["readLater"] is False
    assert [article["readLater"] for article in before] == [False] * 5
    assert [article["readLater"] for article in after] == [True] * 5


@pytest.mark.parametrize("viewer", ["other", "anonymous", "bad-token"])
def test_read_later_is_false_for_everyone_but_the_owner(client, record_property, viewer):
    record_property("wi", "add-read-later#1.4")
    writer = _register(client, "writer")
    reader = _register(client)
    other = _register(client, "other")
    slug = _create(client, writer)["slug"]
    _save(client, slug, reader)
    headers = {"other": other, "anonymous": {}, "bad-token": {"Authorization": "Token abc.def.ghi"}}[viewer]

    assert _read(client, slug, headers)["readLater"] is False
    assert _item(client, "/api/articles", slug, headers)["readLater"] is False


@pytest.mark.parametrize("path", ["/api/articles?tag=later-count", "/api/user/read-later"], ids=["all", "read-later"])
def test_list_query_count_does_not_grow_with_saved_articles(client, connection, record_property, path):
    record_property("wi", "add-read-later#1.4")
    writer = _register(client, "writer")
    reader = _register(client)

    def publish_saved(title):
        _save(client, _create(client, writer, title, tagList=["later-count"])["slug"], reader)

    def measure():
        statements = []

        def count(conn, cursor, statement, parameters, context, executemany):
            statements.append(statement)

        event.listen(connection, "before_cursor_execute", count)
        try:
            response = client.get(path, headers=reader)
        finally:
            event.remove(connection, "before_cursor_execute", count)
        assert response.status_code == 200
        return len(statements), [article["readLater"] for article in response.json()["articles"]]

    publish_saved("bir")
    one_count, one_saved = measure()
    for title in ("iki", "üç", "dört"):
        publish_saved(title)

    many_count, many_saved = measure()

    assert one_saved == [True]
    assert many_saved == [True] * 4
    assert many_count == one_count
