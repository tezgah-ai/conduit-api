"""`/api/articles/{slug}/comments` endpoint'leri."""
import re
from datetime import datetime

import pytest
from sqlalchemy import event

ARTICLE_NOT_FOUND = {"errors": {"article": ["not found"]}}
COMMENT_NOT_FOUND = {"errors": {"comment": ["not found"]}}
FORBIDDEN = {"errors": {"comment": ["forbidden"]}}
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


def _article(client, headers):
    """Makale oluşturur ve slug'ını döner."""
    article = {"title": "How to train your dragon", "description": "d", "body": "b"}
    response = client.post("/api/articles", headers=headers, json={"article": article})
    assert response.status_code == 201
    return response.json()["article"]["slug"]


def _comment(client, headers, slug, body="It takes a Jacobian"):
    response = client.post(f"/api/articles/{slug}/comments", headers=headers, json={"comment": {"body": body}})
    assert response.status_code == 201
    return response.json()["comment"]


def _list(client, slug):
    response = client.get(f"/api/articles/{slug}/comments")
    assert response.status_code == 200
    return response.json()["comments"]


def _time(value):
    assert "T" in value
    parsed = datetime.fromisoformat(value)
    assert parsed.tzinfo is not None
    return parsed


# 1.3: ekleme


def test_post_comment_returns_created_comment(client, record_property):
    record_property("wi", "add-comments#1.3")
    slug = _article(client, _register(client, "writer"))
    headers = _register(client)
    profile = {"bio": "I work at statefarm", "image": "https://example.com/jake.png"}
    assert client.put("/api/user", headers=headers, json={"user": profile}).status_code == 200

    comment = _comment(client, headers, slug)

    assert type(comment.pop("id")) is int
    _time(comment.pop("createdAt"))
    _time(comment.pop("updatedAt"))
    assert comment == {
        "body": "It takes a Jacobian",
        "author": {"username": "jake", **profile, "following": False},
        "hidden": False,
        "editedAt": None,
        "parentId": None,
        "likesCount": 0,
        "liked": False,
        "reported": False,
        "picked": False,
    }


@BAD_IDENTITY
@pytest.mark.parametrize("exists", [True, False], ids=["existing", "missing"])
def test_post_comment_checks_identity_first(client, record_property, exists, headers, message):
    record_property("wi", "add-comments#1.3")
    slug = _article(client, _register(client)) if exists else "no-such-article"

    response = client.post(f"/api/articles/{slug}/comments", headers=headers, json={"comment": {}})

    assert response.status_code == 401
    assert response.json() == {"errors": {"token": [message]}}
    if exists:
        assert _list(client, slug) == []


@pytest.mark.parametrize("body", ["x", ""], ids=["valid-body", "invalid-body"])
def test_post_comment_to_missing_article_returns_not_found_before_fields(client, record_property, body):
    record_property("wi", "add-comments#1.3")
    headers = _register(client)

    response = client.post("/api/articles/no-such-article/comments", headers=headers, json={"comment": {"body": body}})

    assert response.status_code == 404
    assert response.json() == ARTICLE_NOT_FOUND


@pytest.mark.parametrize(
    ("payload", "message"),
    [
        ({"comment": {"body": ""}}, "can't be blank"),
        ({"comment": {"body": None}}, "can't be blank"),
        ({"comment": {}}, "can't be blank"),
        ({"comment": {"body": 5}}, "is invalid"),
        (None, "can't be blank"),
    ],
    ids=["empty", "null", "missing", "number", "no-payload"],
)
def test_post_comment_with_invalid_body_creates_nothing(client, record_property, payload, message):
    record_property("wi", "add-comments#1.3")
    headers = _register(client)
    slug = _article(client, headers)

    response = client.post(f"/api/articles/{slug}/comments", headers=headers, json=payload)

    assert response.status_code == 422
    assert response.json() == {"errors": {"body": [message]}}
    assert _list(client, slug) == []


# 1.4: listeleme


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Token abc.def.ghi"}], ids=["anonymous", "bad-token"])
def test_get_comments_returns_newest_first_without_session(client, record_property, headers):
    record_property("wi", "add-comments#1.4")
    author = _register(client)
    slug = _article(client, author)
    other_slug = _article(client, author)
    first = _comment(client, author, slug, "ilk")
    _comment(client, author, other_slug, "öteki")
    second = _comment(client, _register(client, "other"), slug, "ikinci")

    response = client.get(f"/api/articles/{slug}/comments", headers=headers)

    assert response.status_code == 200
    assert response.json() == {"comments": [second, first]}


def test_get_comments_of_article_without_comments_is_empty(client, record_property):
    record_property("wi", "add-comments#1.4")
    slug = _article(client, _register(client))

    response = client.get(f"/api/articles/{slug}/comments")

    assert response.status_code == 200
    assert response.json() == {"comments": []}


def test_get_comments_of_missing_article_returns_not_found(client, record_property):
    record_property("wi", "add-comments#1.4")

    response = client.get("/api/articles/no-such-article/comments")

    assert response.status_code == 404
    assert response.json() == ARTICLE_NOT_FOUND


# 1.5: silme


def test_delete_own_comment_removes_only_it(client, record_property):
    record_property("wi", "add-comments#1.5")
    slug = _article(client, _register(client, "writer"))
    headers = _register(client)
    kept = _comment(client, headers, slug, "kalacak")
    removed = _comment(client, headers, slug, "silinecek")

    response = client.delete(f"/api/articles/{slug}/comments/{removed['id']}", headers=headers)

    assert response.status_code == 204
    assert response.content == b""
    assert _list(client, slug) == [kept]


@BAD_IDENTITY
@pytest.mark.parametrize("target", ["existing", "missing-comment", "non-numeric", "missing-article"])
def test_delete_comment_checks_identity_first(client, record_property, target, headers, message):
    record_property("wi", "add-comments#1.5")
    author = _register(client)
    slug = _article(client, author)
    comment = _comment(client, author, slug)
    path = {
        "existing": f"/api/articles/{slug}/comments/{comment['id']}",
        "missing-comment": f"/api/articles/{slug}/comments/{comment['id'] + 1000}",
        "non-numeric": f"/api/articles/{slug}/comments/abc",
        "missing-article": f"/api/articles/no-such-article/comments/{comment['id']}",
    }[target]

    response = client.delete(path, headers=headers)

    assert response.status_code == 401
    assert response.json() == {"errors": {"token": [message]}}
    assert _list(client, slug) == [comment]


@pytest.mark.parametrize("comment_id", ["1", "abc"], ids=["numeric", "non-numeric"])
def test_delete_comment_of_missing_article_returns_article_not_found(client, record_property, comment_id):
    record_property("wi", "add-comments#1.5")
    headers = _register(client)

    response = client.delete(f"/api/articles/no-such-article/comments/{comment_id}", headers=headers)

    assert response.status_code == 404
    assert response.json() == ARTICLE_NOT_FOUND


@pytest.mark.parametrize(
    "comment_id",
    ["abc", "1.5", "-1", "0", "2147483648", "9223372036854775808", "9" * 5000],
    ids=["letters", "decimal", "negative", "zero", "above-int", "above-bigint", "very-long"],
)
def test_delete_invalid_comment_id_returns_not_found(client, record_property, comment_id):
    record_property("wi", "add-comments#1.5")
    headers = _register(client)
    slug = _article(client, headers)
    comment = _comment(client, headers, slug)

    response = client.delete(f"/api/articles/{slug}/comments/{comment_id}", headers=headers)

    assert response.status_code == 404
    assert response.json() == COMMENT_NOT_FOUND
    assert _list(client, slug) == [comment]


def test_delete_missing_comment_returns_not_found(client, record_property):
    record_property("wi", "add-comments#1.5")
    headers = _register(client)
    slug = _article(client, headers)
    comment = _comment(client, headers, slug)
    path = f"/api/articles/{slug}/comments/{comment['id']}"
    assert client.delete(path, headers=headers).status_code == 204

    response = client.delete(path, headers=headers)

    assert response.status_code == 404
    assert response.json() == COMMENT_NOT_FOUND


@pytest.mark.parametrize("username", ["jake", "other"], ids=["owner", "non-owner"])
def test_delete_comment_through_another_article_returns_not_found(client, record_property, username):
    record_property("wi", "add-comments#1.5")
    owner = _register(client)
    slug = _article(client, owner)
    other_slug = _article(client, owner)
    comment = _comment(client, owner, slug)
    headers = owner if username == "jake" else _register(client, username)

    response = client.delete(f"/api/articles/{other_slug}/comments/{comment['id']}", headers=headers)

    assert response.status_code == 404
    assert response.json() == COMMENT_NOT_FOUND
    assert _list(client, slug) == [comment]


@pytest.mark.parametrize("requester", ["third-user", "author-of-another-article"])
def test_delete_comment_of_another_user_is_forbidden(client, record_property, requester):
    record_property("wi", "add-comments#1.5")
    writer = _register(client, "writer")
    slug = _article(client, writer)
    comment = _comment(client, _register(client), slug)
    headers = _register(client, "third")
    if requester == "author-of-another-article":
        _article(client, headers)

    response = client.delete(f"/api/articles/{slug}/comments/{comment['id']}", headers=headers)

    assert response.status_code == 403
    assert response.json() == FORBIDDEN
    assert _list(client, slug) == [comment]


# add-author-comment-deletion: makale yazarının silmesi


def test_article_author_deletes_comment_of_another_user(client, record_property):
    record_property("wi", "add-author-comment-deletion#1.1")
    writer = _register(client, "writer")
    slug = _article(client, writer)
    owner = _register(client)
    kept = _comment(client, owner, slug, "kalacak")
    removed = _comment(client, owner, slug, "silinecek")

    response = client.delete(f"/api/articles/{slug}/comments/{removed['id']}", headers=writer)

    assert response.status_code == 204
    assert response.content == b""
    assert _list(client, slug) == [kept]


def test_article_author_permission_is_limited_to_own_article(client, record_property):
    record_property("wi", "add-author-comment-deletion#1.3")
    ali = _register(client, "ali")
    ayse = _register(client, "ayse")
    ali_slug = _article(client, ali)
    ayse_slug = _article(client, ayse)
    comment = _comment(client, _register(client), ayse_slug)

    through_own = client.delete(f"/api/articles/{ali_slug}/comments/{comment['id']}", headers=ali)
    through_other = client.delete(f"/api/articles/{ayse_slug}/comments/{comment['id']}", headers=ali)

    assert through_own.status_code == 404
    assert through_own.json() == COMMENT_NOT_FOUND
    assert through_other.status_code == 403
    assert through_other.json() == FORBIDDEN
    assert _list(client, ayse_slug) == [comment]
    # Aynı yorumu o makalenin yazarı silebilir.
    assert client.delete(f"/api/articles/{ayse_slug}/comments/{comment['id']}", headers=ayse).status_code == 204
    assert _list(client, ayse_slug) == []


def test_owner_delete_after_article_author_delete_returns_not_found(client, record_property):
    record_property("wi", "add-author-comment-deletion#1.2")
    writer = _register(client, "writer")
    slug = _article(client, writer)
    owner = _register(client)
    comment = _comment(client, owner, slug)
    path = f"/api/articles/{slug}/comments/{comment['id']}"

    first = client.delete(path, headers=writer)
    second = client.delete(path, headers=owner)

    assert first.status_code == 204
    assert second.status_code == 404
    assert second.json() == COMMENT_NOT_FOUND


def test_comment_deleted_during_author_delete_is_not_a_server_error(client, connection, record_property):
    record_property("wi", "add-author-comment-deletion#1.2")
    writer = _register(client, "writer")
    slug = _article(client, writer)
    owner = _register(client)
    kept = _comment(client, owner, slug, "kalacak")
    comment = _comment(client, owner, slug, "silinecek")
    deleted = []
    # Yorumu silen (`DELETE`) ya da kilitleyen (`SELECT ... FOR UPDATE`) ilk sorgudan hemen önce,
    # öteki isteğin yaptığı gibi yorumu siler.
    delete_or_lock = re.compile(
        r"^\s*(DELETE\s+FROM\s+comments\b|SELECT\b.*\bFROM\s+comments\b.*\bFOR\s+(NO\s+KEY\s+)?UPDATE\b)",
        re.IGNORECASE | re.DOTALL,
    )

    def delete_first(conn, cursor, statement, parameters, context, executemany):
        if not deleted and delete_or_lock.search(statement):
            deleted.append(True)
            cursor.connection.execute("DELETE FROM comments WHERE id = %s", (comment["id"],))

    event.listen(connection, "before_cursor_execute", delete_first)
    try:
        response = client.delete(f"/api/articles/{slug}/comments/{comment['id']}", headers=writer)
    finally:
        event.remove(connection, "before_cursor_execute", delete_first)

    assert response.status_code in (204, 404)
    assert deleted == [True]
    assert _list(client, slug) == [kept]


# 1.1: makale silme


def test_delete_article_with_comments_succeeds(client, record_property):
    record_property("wi", "add-comments#1.1")
    writer = _register(client, "writer")
    slug = _article(client, writer)
    _comment(client, _register(client), slug)

    response = client.delete(f"/api/articles/{slug}", headers=writer)

    assert response.status_code == 204
    after = client.get(f"/api/articles/{slug}/comments")
    assert after.status_code == 404
    assert after.json() == ARTICLE_NOT_FOUND
