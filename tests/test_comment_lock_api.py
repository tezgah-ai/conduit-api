"""Yorum kapatma: `POST`/`DELETE /api/articles/{slug}/comment-lock` ve `commentsClosed` alanı."""
import pytest

ARTICLE_NOT_FOUND = {"errors": {"article": ["not found"]}}
FORBIDDEN = {"errors": {"article": ["forbidden"]}}
CLOSED = {"errors": {"comments": ["closed"]}}
FUTURE = "2099-01-15T12:30:00Z"
METHODS = pytest.mark.parametrize("method", ["POST", "DELETE"])
BAD_IDENTITY = pytest.mark.parametrize(
    ("headers", "message"),
    [
        ({}, "is missing"),
        ({"Authorization": "Token abc.def.ghi"}, "is invalid"),
    ],
    ids=["no-header", "bad-token"],
)


def _register(client, username="jake"):
    """Kullanıcıyı kaydeder ve `Authorization` header'ını döner."""
    user = {"username": username, "email": f"{username}@jake.jake", "password": "jakejake"}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _create(client, headers, **changes):
    article = {"title": "How to train your dragon", "description": "d", "body": "b", "tagList": ["dragons"], **changes}
    response = client.post("/api/articles", headers=headers, json={"article": article})
    assert response.status_code == 201
    return response.json()["article"]


def _read(client, slug, headers=None):
    response = client.get(f"/api/articles/{slug}", headers=headers or {})
    assert response.status_code == 200
    return response.json()["article"]


def _lock(client, method, slug, headers):
    return client.request(method, f"/api/articles/{slug}/comment-lock", headers=headers)


def _close(client, slug, headers):
    response = _lock(client, "POST", slug, headers)
    assert response.status_code == 200
    return response.json()["article"]


def _open(client, slug, headers):
    response = _lock(client, "DELETE", slug, headers)
    assert response.status_code == 200
    return response.json()["article"]


def _post_comment(client, slug, headers, body="It takes a Jacobian"):
    return client.post(f"/api/articles/{slug}/comments", headers=headers, json={"comment": {"body": body}})


def _comments(client, slug, headers=None):
    response = client.get(f"/api/articles/{slug}/comments", headers=headers or {})
    assert response.status_code == 200
    return response.json()["comments"]


# 1.2: `commentsClosed` alanı


def _list_item(client, path, slug, headers):
    response = client.get(path, headers=headers)
    assert response.status_code == 200
    return next(article for article in response.json()["articles"] if article["slug"] == slug)


def test_open_article_has_false_comments_closed_in_every_response(client, record_property):
    record_property("wi", "close-article-comments#1.2")
    writer = _register(client, "writer")
    reader = _register(client)
    assert client.post("/api/profiles/writer/follow", headers=reader).status_code == 200
    created = _create(client, writer)
    draft = _create(client, writer, draft=True)
    slug = created["slug"]

    updated = client.put(f"/api/articles/{slug}", headers=writer, json={"article": {"body": "yeni"}})
    favorited = client.post(f"/api/articles/{slug}/favorite", headers=reader)
    listed = _list_item(client, "/api/articles", slug, {})
    feed = _list_item(client, "/api/articles/feed", slug, reader)
    drafts = _list_item(client, "/api/articles/drafts", draft["slug"], writer)
    unfavorited = client.delete(f"/api/articles/{slug}/favorite", headers=reader)

    assert created["commentsClosed"] is False
    assert draft["commentsClosed"] is False
    assert _read(client, slug)["commentsClosed"] is False
    assert updated.json()["article"]["commentsClosed"] is False
    assert favorited.json()["article"]["commentsClosed"] is False
    assert unfavorited.json()["article"]["commentsClosed"] is False
    assert listed["commentsClosed"] is False
    assert feed["commentsClosed"] is False
    assert drafts["commentsClosed"] is False


def test_closed_article_has_true_comments_closed_in_every_response(client, record_property):
    record_property("wi", "close-article-comments#1.2")
    writer = _register(client, "writer")
    reader = _register(client)
    assert client.post("/api/profiles/writer/follow", headers=reader).status_code == 200
    slug = _create(client, writer)["slug"]
    other = _create(client, writer)["slug"]
    _close(client, slug, writer)

    updated = client.put(f"/api/articles/{slug}", headers=writer, json={"article": {"body": "yeni"}})
    favorited = client.post(f"/api/articles/{slug}/favorite", headers=reader)
    listed = _list_item(client, "/api/articles", slug, {})
    by_favorite = _list_item(client, "/api/articles?favorited=jake", slug, {})
    feed = _list_item(client, "/api/articles/feed", slug, reader)
    unfavorited = client.delete(f"/api/articles/{slug}/favorite", headers=reader)

    assert _read(client, slug)["commentsClosed"] is True
    assert updated.json()["article"]["commentsClosed"] is True
    assert favorited.json()["article"]["commentsClosed"] is True
    assert unfavorited.json()["article"]["commentsClosed"] is True
    assert listed["commentsClosed"] is True
    assert by_favorite["commentsClosed"] is True
    assert feed["commentsClosed"] is True
    assert _read(client, other)["commentsClosed"] is False


# 1.3: endpoint'ler ve kontroller


def test_comment_lock_returns_article_and_changes_only_comments_closed(client, record_property):
    record_property("wi", "close-article-comments#1.3")
    writer = _register(client, "writer")
    reader = _register(client)
    slug = _create(client, writer)["slug"]
    assert client.post(f"/api/articles/{slug}/favorite", headers=reader).status_code == 200
    before = _read(client, slug, writer)

    closed = _close(client, slug, writer)
    read_closed = _read(client, slug, writer)
    opened = _open(client, slug, writer)

    assert closed == {**before, "commentsClosed": True}
    assert read_closed == closed
    assert opened == before
    assert _read(client, slug, writer) == before


def test_repeated_comment_lock_requests_give_the_same_result(client, record_property):
    record_property("wi", "close-article-comments#1.3")
    writer = _register(client, "writer")
    slug = _create(client, writer)["slug"]

    first_open = _open(client, slug, writer)
    closed = [_close(client, slug, writer) for _ in range(2)]
    opened = [_open(client, slug, writer) for _ in range(2)]

    assert first_open["commentsClosed"] is False
    assert closed[0] == closed[1] == {**first_open, "commentsClosed": True}
    assert opened == [first_open, first_open]


@METHODS
@BAD_IDENTITY
@pytest.mark.parametrize("target", ["published", "draft", "missing"])
def test_comment_lock_checks_identity_first(client, record_property, method, headers, message, target):
    record_property("wi", "close-article-comments#1.3")
    writer = _register(client, "writer")
    published = _create(client, writer)["slug"]
    draft = _create(client, writer, draft=True)["slug"]
    slug = {"published": published, "draft": draft, "missing": "no-such-article"}[target]

    response = _lock(client, method, slug, headers)

    assert response.status_code == 401
    assert response.json() == {"errors": {"token": [message]}}
    assert _read(client, published)["commentsClosed"] is False


@METHODS
@pytest.mark.parametrize("requester", ["writer", "reader"])
@pytest.mark.parametrize(
    "changes",
    [None, {"draft": True}, {"publishAt": FUTURE}],
    ids=["missing", "draft", "scheduled"],
)
def test_comment_lock_of_unpublished_article_returns_not_found(client, record_property, method, requester, changes):
    record_property("wi", "close-article-comments#1.3")
    headers = {"writer": _register(client, "writer"), "reader": _register(client)}
    slug = "no-such-article" if changes is None else _create(client, headers["writer"], **changes)["slug"]

    response = _lock(client, method, slug, headers[requester])

    assert response.status_code == 404
    assert response.json() == ARTICLE_NOT_FOUND


@METHODS
@pytest.mark.parametrize("closed", [True, False], ids=["closed", "open"])
def test_comment_lock_by_non_author_is_forbidden_and_changes_nothing(client, record_property, method, closed):
    record_property("wi", "close-article-comments#1.3")
    writer = _register(client, "writer")
    reader = _register(client)
    slug = _create(client, writer)["slug"]
    if closed:
        _close(client, slug, writer)

    response = _lock(client, method, slug, reader)

    assert response.status_code == 403
    assert response.json() == FORBIDDEN
    assert _read(client, slug)["commentsClosed"] is closed


# 1.4: kapalı makaleye yorum


@pytest.mark.parametrize("requester", ["writer", "reader"])
@pytest.mark.parametrize(
    "content",
    [
        b'{"comment": {"body": "x"}}',
        b'{"comment": {"body": ""}}',
        b'{"comment": {"body": 5}}',
        b'{"comment": {}}',
        b"",
    ],
    ids=["valid", "empty", "number", "missing", "no-payload"],
)
def test_comment_on_closed_article_is_rejected_before_body_validation(client, record_property, requester, content):
    record_property("wi", "close-article-comments#1.4")
    headers = {"writer": _register(client, "writer"), "reader": _register(client)}
    slug = _create(client, headers["writer"])["slug"]
    _close(client, slug, headers["writer"])

    response = client.post(
        f"/api/articles/{slug}/comments",
        headers={**headers[requester], "Content-Type": "application/json"},
        content=content,
    )

    assert response.status_code == 403
    assert response.json() == CLOSED
    assert _comments(client, slug, headers["writer"]) == []


@BAD_IDENTITY
def test_comment_on_closed_article_checks_identity_first(client, record_property, headers, message):
    record_property("wi", "close-article-comments#1.4")
    writer = _register(client, "writer")
    slug = _create(client, writer)["slug"]
    _close(client, slug, writer)

    response = _post_comment(client, slug, headers, body="")

    assert response.status_code == 401
    assert response.json() == {"errors": {"token": [message]}}


def test_closing_one_article_keeps_others_open_and_reopening_accepts_comments(client, record_property):
    record_property("wi", "close-article-comments#1.4")
    writer = _register(client, "writer")
    reader = _register(client)
    slug = _create(client, writer)["slug"]
    other = _create(client, writer)["slug"]
    _close(client, slug, writer)

    on_other = _post_comment(client, other, reader)
    _open(client, slug, writer)
    after_reopen = _post_comment(client, slug, reader)

    assert on_other.status_code == 201
    assert after_reopen.status_code == 201
    assert _comments(client, slug) == [after_reopen.json()["comment"]]


# 1.5: kapalı makalede mevcut yorumlar


def test_existing_comments_stay_listed_and_manageable_on_closed_article(client, record_property):
    record_property("wi", "close-article-comments#1.5")
    writer = _register(client, "writer")
    reader = _register(client)
    slug = _create(client, writer)["slug"]
    created = _post_comment(client, slug, reader)
    assert created.status_code == 201
    comment = created.json()["comment"]
    path = f"/api/articles/{slug}/comments/{comment['id']}"
    _close(client, slug, writer)

    listed = _comments(client, slug)
    edited = client.put(path, headers=reader, json={"comment": {"body": "yeni metin"}})
    hidden = client.post(f"{path}/hide", headers=writer)
    shown = client.delete(f"{path}/hide", headers=writer)
    deleted = client.delete(path, headers=reader)

    assert listed == [comment]
    assert edited.status_code == 200
    assert hidden.status_code == 200
    assert shown.status_code == 200
    assert deleted.status_code == 204
    assert _comments(client, slug) == []
    assert _read(client, slug)["commentsClosed"] is True
