"""Yorum moderasyonu: `/api/articles/{slug}/comments/{id}/hide`, gizli yorumun görünürlüğü ve `hidden` alanı."""
import pytest

ARTICLE_NOT_FOUND = {"errors": {"article": ["not found"]}}
COMMENT_NOT_FOUND = {"errors": {"comment": ["not found"]}}
FORBIDDEN = {"errors": {"comment": ["forbidden"]}}
BAD_TOKEN = {"Authorization": "Token abc.def.ghi"}
# `POST` gizler, `DELETE` yeniden açar.
METHODS = pytest.mark.parametrize("method", ["POST", "DELETE"], ids=["hide", "unhide"])


def _register(client, username="jake"):
    """Kullanıcıyı kaydeder ve `Authorization` header'ını döner."""
    user = {"username": username, "email": f"{username}@jake.jake", "password": "jakejake"}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _article(client, headers, **fields):
    """Makale oluşturur ve slug'ını döner."""
    article = {"title": "How to train your dragon", "description": "d", "body": "b", **fields}
    response = client.post("/api/articles", headers=headers, json={"article": article})
    assert response.status_code == 201
    return response.json()["article"]["slug"]


def _comment(client, headers, slug, body="It takes a Jacobian"):
    response = client.post(f"/api/articles/{slug}/comments", headers=headers, json={"comment": {"body": body}})
    assert response.status_code == 201
    return response.json()["comment"]


def _list(client, slug, headers=None):
    response = client.get(f"/api/articles/{slug}/comments", headers=headers or {})
    assert response.status_code == 200
    return response.json()["comments"]


def _path(slug, comment_id):
    return f"/api/articles/{slug}/comments/{comment_id}/hide"


def _moderate(client, method, headers, slug, comment_id):
    """İsteğin başarılı olduğunu doğrular ve dönen Comment'i verir."""
    response = client.request(method, _path(slug, comment_id), headers=headers)
    assert response.status_code == 200
    return response.json()["comment"]


def _setup(client):
    """Yazar, makalesi ve başka bir kullanıcının yorumu: `(yazar, yorum sahibi, slug, yorum)`."""
    writer = _register(client, "writer")
    owner = _register(client)
    slug = _article(client, writer)
    return writer, owner, slug, _comment(client, owner, slug)


# 1.2: gizleme ve açma


def test_hide_and_unhide_return_the_comment_with_only_hidden_changed(client, record_property):
    record_property("wi", "add-comment-moderation#1.2")
    writer, _, slug, comment = _setup(client)

    hidden = _moderate(client, "POST", writer, slug, comment["id"])
    shown = _moderate(client, "DELETE", writer, slug, comment["id"])

    assert hidden == {**comment, "hidden": True}
    assert shown == {**comment, "hidden": False}
    assert _list(client, slug) == [shown]


@pytest.mark.parametrize(("method", "hidden"), [("POST", True), ("DELETE", False)], ids=["hide", "unhide"])
def test_repeated_moderation_request_gives_the_same_result(client, record_property, method, hidden):
    record_property("wi", "add-comment-moderation#1.2")
    writer, _, slug, comment = _setup(client)

    first = _moderate(client, method, writer, slug, comment["id"])
    second = _moderate(client, method, writer, slug, comment["id"])

    assert first == second == {**comment, "hidden": hidden}


def test_moderation_response_following_is_relative_to_requester(client, record_property):
    record_property("wi", "add-comment-moderation#1.2")
    writer, _, slug, comment = _setup(client)
    assert client.post("/api/profiles/jake/follow", headers=writer).status_code == 200

    hidden = _moderate(client, "POST", writer, slug, comment["id"])
    shown = _moderate(client, "DELETE", writer, slug, comment["id"])

    assert hidden["author"]["following"] is True
    assert shown["author"]["following"] is True


def test_article_author_can_hide_own_comment(client, record_property):
    record_property("wi", "add-comment-moderation#1.2")
    writer = _register(client, "writer")
    slug = _article(client, writer)
    comment = _comment(client, writer, slug)

    assert _moderate(client, "POST", writer, slug, comment["id"]) == {**comment, "hidden": True}
    assert _list(client, slug) == []


@METHODS
@pytest.mark.parametrize(
    ("headers", "message"), [({}, "is missing"), (BAD_TOKEN, "is invalid")], ids=["no-header", "bad-token"]
)
@pytest.mark.parametrize("target", ["existing", "missing-comment", "missing-article"])
def test_moderation_checks_identity_first(client, record_property, method, headers, message, target):
    record_property("wi", "add-comment-moderation#1.2")
    _, _, slug, comment = _setup(client)
    path = {
        "existing": _path(slug, comment["id"]),
        "missing-comment": _path(slug, "abc"),
        "missing-article": _path("no-such-article", comment["id"]),
    }[target]

    response = client.request(method, path, headers=headers)

    assert response.status_code == 401
    assert response.json() == {"errors": {"token": [message]}}
    assert _list(client, slug) == [comment]


@METHODS
@pytest.mark.parametrize("comment_id", ["1", "abc"], ids=["numeric", "non-numeric"])
def test_moderation_of_missing_article_returns_article_not_found(client, record_property, method, comment_id):
    record_property("wi", "add-comment-moderation#1.2")
    headers = _register(client)

    response = client.request(method, _path("no-such-article", comment_id), headers=headers)

    assert response.status_code == 404
    assert response.json() == ARTICLE_NOT_FOUND


@METHODS
def test_moderation_on_draft_returns_article_not_found_even_for_author(client, record_property, method):
    record_property("wi", "add-comment-moderation#1.2")
    writer = _register(client, "writer")
    slug = _article(client, writer, draft=True)

    response = client.request(method, _path(slug, 1), headers=writer)

    assert response.status_code == 404
    assert response.json() == ARTICLE_NOT_FOUND


# Yorum kontrolü yazarlık kontrolünden öncedir: yazar olmayan da 404 alır.
@METHODS
@pytest.mark.parametrize("requester", ["writer", "owner"])
@pytest.mark.parametrize(
    "comment_id",
    [None, "abc", "0", "-1", "2147483648", "9" * 5000],
    ids=["missing", "letters", "zero", "negative", "above-int", "very-long"],
)
def test_moderation_of_missing_comment_returns_not_found(client, record_property, method, requester, comment_id):
    record_property("wi", "add-comment-moderation#1.2")
    writer, owner, slug, comment = _setup(client)
    headers = writer if requester == "writer" else owner
    target = comment["id"] + 1000 if comment_id is None else comment_id

    response = client.request(method, _path(slug, target), headers=headers)

    assert response.status_code == 404
    assert response.json() == COMMENT_NOT_FOUND


@METHODS
@pytest.mark.parametrize("requester", ["writer", "owner"])
def test_moderation_through_another_article_returns_not_found(client, record_property, method, requester):
    record_property("wi", "add-comment-moderation#1.2")
    writer, owner, slug, comment = _setup(client)
    other_slug = _article(client, writer)
    headers = writer if requester == "writer" else owner

    response = client.request(method, _path(other_slug, comment["id"]), headers=headers)

    assert response.status_code == 404
    assert response.json() == COMMENT_NOT_FOUND
    assert _list(client, slug) == [comment]


@METHODS
@pytest.mark.parametrize("requester", ["owner", "third-user"])
@pytest.mark.parametrize("hidden", [True, False], ids=["hidden-comment", "visible-comment"])
def test_moderation_by_non_author_is_forbidden_and_changes_nothing(
    client, record_property, method, requester, hidden
):
    record_property("wi", "add-comment-moderation#1.2")
    writer, owner, slug, comment = _setup(client)
    if hidden:
        _moderate(client, "POST", writer, slug, comment["id"])
    else:
        _moderate(client, "DELETE", writer, slug, comment["id"])
    headers = owner if requester == "owner" else _register(client, "third")

    response = client.request(method, _path(slug, comment["id"]), headers=headers)

    assert response.status_code == 403
    assert response.json() == FORBIDDEN
    assert _list(client, slug, writer) == [{**comment, "hidden": hidden}]


# 1.3: görünürlük


@pytest.mark.parametrize("viewer", ["anonymous", "bad-token", "third-user", "author-of-another-article"])
def test_hidden_comment_is_not_listed_for_others(client, record_property, viewer):
    record_property("wi", "add-comment-moderation#1.3")
    writer, owner, slug, hidden = _setup(client)
    visible = _comment(client, owner, slug, "açık")
    _moderate(client, "POST", writer, slug, hidden["id"])
    if viewer == "third-user":
        headers = _register(client, "third")
    elif viewer == "author-of-another-article":
        headers = _register(client, "third")
        _article(client, headers)
    else:
        headers = BAD_TOKEN if viewer == "bad-token" else {}

    assert _list(client, slug, headers) == [visible]


@pytest.mark.parametrize("viewer", ["article-author", "comment-owner"])
def test_hidden_comment_is_listed_in_order_for_article_author_and_owner(client, record_property, viewer):
    record_property("wi", "add-comment-moderation#1.3")
    writer, owner, slug, first = _setup(client)
    second = _comment(client, owner, slug, "ikinci")
    third = _comment(client, writer, slug, "üçüncü")
    _moderate(client, "POST", writer, slug, second["id"])
    headers = writer if viewer == "article-author" else owner

    assert _list(client, slug, headers) == [third, {**second, "hidden": True}, first]


def test_comment_owner_sees_only_own_hidden_comments(client, record_property):
    record_property("wi", "add-comment-moderation#1.3")
    writer, owner, slug, own = _setup(client)
    other = _comment(client, _register(client, "third"), slug, "başkasının")
    _moderate(client, "POST", writer, slug, own["id"])
    _moderate(client, "POST", writer, slug, other["id"])

    assert _list(client, slug, owner) == [{**own, "hidden": True}]


def test_owner_can_delete_hidden_comment(client, record_property):
    record_property("wi", "add-comment-moderation#1.3")
    writer, owner, slug, comment = _setup(client)
    _moderate(client, "POST", writer, slug, comment["id"])

    response = client.delete(f"/api/articles/{slug}/comments/{comment['id']}", headers=owner)

    assert response.status_code == 204
    assert _list(client, slug, writer) == []


def test_article_author_cannot_delete_hidden_comment_of_another_user(client, record_property):
    record_property("wi", "add-comment-moderation#1.3")
    writer, _, slug, comment = _setup(client)
    _moderate(client, "POST", writer, slug, comment["id"])

    response = client.delete(f"/api/articles/{slug}/comments/{comment['id']}", headers=writer)

    assert response.status_code == 403
    assert response.json() == FORBIDDEN
    assert _list(client, slug, writer) == [{**comment, "hidden": True}]


# 1.4: `hidden` alanı


@pytest.mark.parametrize("extra", [{}, {"hidden": True}], ids=["body-only", "hidden-in-payload"])
def test_new_comment_is_not_hidden(client, record_property, extra):
    record_property("wi", "add-comment-moderation#1.4")
    headers = _register(client)
    slug = _article(client, headers)

    response = client.post(f"/api/articles/{slug}/comments", headers=headers, json={"comment": {"body": "x", **extra}})

    assert response.status_code == 201
    assert response.json()["comment"]["hidden"] is False
    assert [comment["hidden"] for comment in _list(client, slug)] == [False]
