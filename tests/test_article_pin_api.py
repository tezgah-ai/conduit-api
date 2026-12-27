"""Makale sabitleme: `POST`/`DELETE /api/articles/{slug}/pin`, `pinned` alanı ve `pinnedFirst` parametresi."""
import pytest
from sqlalchemy import event

ARTICLE_NOT_FOUND = {"errors": {"article": ["not found"]}}
FORBIDDEN = {"errors": {"article": ["forbidden"]}}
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
    return client.request(method, f"/api/articles/{slug}/pin", headers=headers)


def _pin(client, slug, headers):
    response = _request(client, "POST", slug, headers)
    assert response.status_code == 200
    return response.json()["article"]


def _unpin(client, slug, headers):
    response = _request(client, "DELETE", slug, headers)
    assert response.status_code == 200
    return response.json()["article"]


def _list(client, query, headers=None):
    """Listedeki başlıklar ve `articlesCount`."""
    response = client.get(f"/api/articles?{query}", headers=headers or {})
    assert response.status_code == 200
    body = response.json()
    return [article["title"] for article in body["articles"]], body["articlesCount"]


def _item(client, path, slug, headers=None):
    response = client.get(path, headers=headers or {})
    assert response.status_code == 200
    return next(article for article in response.json()["articles"] if article["slug"] == slug)


# 1.2: endpoint'ler ve kontroller


def test_pin_and_unpin_return_article_and_change_only_pinned(client, record_property):
    record_property("wi", "add-article-pinning#1.2")
    writer = _register(client, "writer")
    reader = _register(client)
    slug = _create(client, writer)["slug"]
    assert client.post(f"/api/articles/{slug}/favorite", headers=reader).status_code == 200
    before = _read(client, slug, writer)

    pinned = _pin(client, slug, writer)
    read_pinned = _read(client, slug, writer)
    unpinned = _unpin(client, slug, writer)

    assert pinned == {**before, "pinned": True}
    assert read_pinned == pinned
    assert unpinned == {**before, "pinned": False}
    assert _read(client, slug, writer) == unpinned


def test_repeated_pin_requests_give_the_same_result(client, record_property):
    record_property("wi", "add-article-pinning#1.2")
    writer = _register(client, "writer")
    slug = _create(client, writer)["slug"]

    never_pinned = _unpin(client, slug, writer)
    pinned = [_pin(client, slug, writer) for _ in range(2)]
    unpinned = [_unpin(client, slug, writer) for _ in range(2)]

    assert never_pinned["pinned"] is False
    assert pinned[0] == pinned[1] == {**never_pinned, "pinned": True}
    assert unpinned == [never_pinned, never_pinned]


def test_new_pin_replaces_only_the_same_authors_pin(client, record_property):
    record_property("wi", "add-article-pinning#1.2")
    writer = _register(client, "writer")
    other = _register(client, "other")
    first = _create(client, writer, "A")["slug"]
    second = _create(client, writer, "B")["slug"]
    others = _create(client, other, "C")["slug"]
    _pin(client, others, other)
    _pin(client, first, writer)

    _pin(client, second, writer)

    assert _read(client, first)["pinned"] is False
    assert _read(client, second)["pinned"] is True
    assert _read(client, others)["pinned"] is True


def test_unpin_of_unpinned_article_keeps_the_pinned_one(client, record_property):
    record_property("wi", "add-article-pinning#1.2")
    writer = _register(client, "writer")
    first = _create(client, writer, "A")["slug"]
    second = _create(client, writer, "B")["slug"]
    _pin(client, first, writer)

    response = _unpin(client, second, writer)

    assert response["pinned"] is False
    assert _read(client, first)["pinned"] is True


@METHODS
@pytest.mark.parametrize(
    ("headers", "message"),
    [({}, "is missing"), ({"Authorization": "Token abc.def.ghi"}, "is invalid")],
    ids=["no-header", "bad-token"],
)
@pytest.mark.parametrize("target", ["published", "draft", "missing"])
def test_pin_checks_identity_first(client, record_property, method, headers, message, target):
    record_property("wi", "add-article-pinning#1.2")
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
def test_pin_of_unpublished_article_returns_not_found(client, record_property, method, requester, changes):
    record_property("wi", "add-article-pinning#1.2")
    headers = {"writer": _register(client, "writer"), "reader": _register(client)}
    slug = "no-such-article" if changes is None else _create(client, headers["writer"], **changes)["slug"]

    response = _request(client, method, slug, headers[requester])

    assert response.status_code == 404
    assert response.json() == ARTICLE_NOT_FOUND


@METHODS
@pytest.mark.parametrize("pinned", [True, False], ids=["pinned", "unpinned"])
def test_pin_by_non_author_is_forbidden_and_changes_nothing(client, record_property, method, pinned):
    record_property("wi", "add-article-pinning#1.2")
    writer = _register(client, "writer")
    reader = _register(client)
    slug = _create(client, writer)["slug"]
    if pinned:
        _pin(client, slug, writer)

    response = _request(client, method, slug, reader)

    assert response.status_code == 403
    assert response.json() == FORBIDDEN
    assert _read(client, slug)["pinned"] is pinned


# 1.4: `pinned` alanı


@pytest.mark.parametrize("pinned", [True, False], ids=["pinned", "unpinned"])
def test_every_article_response_has_pinned(client, record_property, pinned):
    record_property("wi", "add-article-pinning#1.4")
    writer = _register(client, "writer")
    reader = _register(client)
    assert client.post("/api/profiles/writer/follow", headers=reader).status_code == 200
    created = _create(client, writer, tagList=["pin-tag"])
    draft = _create(client, writer, draft=True)
    slug = created["slug"]
    if pinned:
        _pin(client, slug, writer)

    updated = client.put(f"/api/articles/{slug}", headers=writer, json={"article": {"body": "yeni"}})
    favorited = client.post(f"/api/articles/{slug}/favorite", headers=reader)
    locked = client.post(f"/api/articles/{slug}/comment-lock", headers=writer)
    listed = _item(client, "/api/articles", slug)
    tagged = _item(client, "/api/articles?tag=pin-tag", slug)
    by_favorite = _item(client, "/api/articles?favorited=jake", slug)
    feed = _item(client, "/api/articles/feed", slug, reader)
    drafts = _item(client, "/api/articles/drafts", draft["slug"], writer)
    unfavorited = client.delete(f"/api/articles/{slug}/favorite", headers=reader)

    assert created["pinned"] is False
    assert draft["pinned"] is False
    assert drafts["pinned"] is False
    assert _read(client, slug)["pinned"] is pinned
    assert updated.json()["article"]["pinned"] is pinned
    assert favorited.json()["article"]["pinned"] is pinned
    assert unfavorited.json()["article"]["pinned"] is pinned
    assert locked.json()["article"]["pinned"] is pinned
    assert listed["pinned"] is pinned
    assert tagged["pinned"] is pinned
    assert by_favorite["pinned"] is pinned
    assert feed["pinned"] is pinned


def test_list_query_count_does_not_grow_with_pinned_articles(client, connection, record_property):
    record_property("wi", "add-article-pinning#1.4")

    def publish_pinned(username):
        headers = _register(client, username)
        _pin(client, _create(client, headers, username, tagList=["pin-count"])["slug"], headers)

    def measure():
        statements = []

        def count(conn, cursor, statement, parameters, context, executemany):
            statements.append(statement)

        event.listen(connection, "before_cursor_execute", count)
        try:
            response = client.get("/api/articles?tag=pin-count")
        finally:
            event.remove(connection, "before_cursor_execute", count)
        assert response.status_code == 200
        return len(statements), [article["pinned"] for article in response.json()["articles"]]

    publish_pinned("first")
    one_count, one_pinned = measure()
    for username in ("second", "third", "fourth"):
        publish_pinned(username)

    many_count, many_pinned = measure()

    assert one_pinned == [True]
    assert many_pinned == [True] * 4
    assert many_count == one_count


# 1.5: `pinnedFirst`


def _three_with_first_pinned(client, username="writer"):
    """Sırayla `A`, `B`, `C` yayımlar, `A`yı sabitler; header'ı ve başlıktan slug'a sözlüğü döner."""
    headers = _register(client, username)
    slugs = {title: _create(client, headers, title)["slug"] for title in ("A", "B", "C")}
    _pin(client, slugs["A"], headers)
    return headers, slugs


def test_pinned_first_puts_pinned_article_on_top(client, record_property):
    record_property("wi", "add-article-pinning#1.5")
    _three_with_first_pinned(client)

    response = client.get("/api/articles?author=writer&pinnedFirst=true")

    assert response.status_code == 200
    body = response.json()
    assert [article["title"] for article in body["articles"]] == ["A", "C", "B"]
    assert [article["pinned"] for article in body["articles"]] == [True, False, False]
    assert body["articlesCount"] == 3


@pytest.mark.parametrize(
    ("page", "expected"),
    [
        ("limit=1&offset=0", ["A"]),
        ("limit=1&offset=1", ["C"]),
        ("limit=2&offset=1", ["C", "B"]),
        ("limit=2&offset=2", ["B"]),
    ],
)
def test_pagination_applies_to_pinned_order(client, record_property, page, expected):
    record_property("wi", "add-article-pinning#1.5")
    _three_with_first_pinned(client)

    assert _list(client, f"author=writer&pinnedFirst=true&{page}") == (expected, 3)


@pytest.mark.parametrize(
    "query",
    [
        "author=writer",
        "author=writer&pinnedFirst=false",
        "author=writer&pinnedFirst=True",
        "author=writer&pinnedFirst=1",
        "author=writer&pinnedFirst=",
        "pinnedFirst=true",
    ],
    ids=["absent", "false", "capitalized", "one", "empty", "no-author"],
)
def test_order_is_unchanged_without_author_and_true(client, record_property, query):
    record_property("wi", "add-article-pinning#1.5")
    _three_with_first_pinned(client)

    titles, _ = _list(client, query)

    assert [title for title in titles if title in ("A", "B", "C")] == ["C", "B", "A"]


def test_pinned_first_goes_before_favorites_order(client, record_property):
    record_property("wi", "add-article-pinning#1.5")
    _, slugs = _three_with_first_pinned(client)
    reader = _register(client)
    assert client.post(f"/api/articles/{slugs['B']}/favorite", headers=reader).status_code == 200

    assert _list(client, "author=writer&sort=favorites") == (["B", "C", "A"], 3)
    assert _list(client, "author=writer&sort=favorites&pinnedFirst=true") == (["A", "B", "C"], 3)


def test_pinned_article_outside_the_filter_is_not_added(client, record_property):
    record_property("wi", "add-article-pinning#1.5")
    writer = _register(client, "writer")
    pinned = _create(client, writer, "A")["slug"]
    _create(client, writer, "B", tagList=["pin-filter"])
    _create(client, writer, "C", tagList=["pin-filter"])
    _pin(client, pinned, writer)

    assert _list(client, "author=writer&tag=pin-filter&pinnedFirst=true") == (["C", "B"], 2)


def test_pinned_first_with_another_author_filter_uses_that_authors_pin(client, record_property):
    record_property("wi", "add-article-pinning#1.5")
    _three_with_first_pinned(client)
    other = _register(client, "other")
    _create(client, other, "D")
    _create(client, other, "E")

    assert _list(client, "author=other&pinnedFirst=true") == (["E", "D"], 2)


# 1.6: silme


def test_deleted_pinned_article_leaves_the_list_and_another_can_be_pinned(client, record_property):
    record_property("wi", "add-article-pinning#1.6")
    writer, slugs = _three_with_first_pinned(client)

    assert client.delete(f"/api/articles/{slugs['A']}", headers=writer).status_code == 204

    assert _list(client, "author=writer&pinnedFirst=true") == (["C", "B"], 2)
    assert _pin(client, slugs["B"], writer)["pinned"] is True
    assert _list(client, "author=writer&pinnedFirst=true") == (["B", "C"], 2)


def test_deleting_account_with_pin_succeeds_and_keeps_other_pins(client, record_property):
    record_property("wi", "add-article-pinning#1.6")
    writer, _ = _three_with_first_pinned(client)
    other = _register(client, "other")
    kept = _create(client, other, "D")["slug"]
    _pin(client, kept, other)

    response = client.request("DELETE", "/api/user", headers=writer, json={"user": {"password": "jakejake"}})

    assert response.status_code == 204
    assert _list(client, "author=writer&pinnedFirst=true") == ([], 0)
    assert _read(client, kept)["pinned"] is True
