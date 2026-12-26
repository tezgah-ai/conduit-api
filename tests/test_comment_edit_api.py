"""Yorum düzenleme: `PUT /api/articles/{slug}/comments/{id}` ve `editedAt` alanı."""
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


def _list(client, slug, headers=None):
    response = client.get(f"/api/articles/{slug}/comments", headers=headers or {})
    assert response.status_code == 200
    return response.json()["comments"]


def _path(slug, comment_id):
    return f"/api/articles/{slug}/comments/{comment_id}"


def _edit(client, headers, slug, comment_id, body):
    """İsteğin başarılı olduğunu doğrular ve dönen Comment'i verir."""
    response = client.put(_path(slug, comment_id), headers=headers, json={"comment": {"body": body}})
    assert response.status_code == 200
    return response.json()["comment"]


def _time(value):
    assert "T" in value
    parsed = datetime.fromisoformat(value)
    assert parsed.tzinfo is not None
    return parsed


def _setup(client):
    """Yazar, makalesi ve başka bir kullanıcının yorumu: `(yazar, yorum sahibi, slug, yorum)`."""
    writer = _register(client, "writer")
    owner = _register(client)
    slug = _article(client, writer)
    return writer, owner, slug, _comment(client, owner, slug)


# 1.2: `editedAt` alanı


def test_unedited_comment_has_null_edited_at_in_every_response(client, record_property):
    record_property("wi", "add-comment-editing#1.2")
    writer, _, slug, comment = _setup(client)
    path = f"{_path(slug, comment['id'])}/hide"

    hidden = client.post(path, headers=writer)
    shown = client.delete(path, headers=writer)

    assert comment["editedAt"] is None
    assert hidden.json()["comment"]["editedAt"] is None
    assert shown.json()["comment"]["editedAt"] is None
    assert _list(client, slug)[0]["editedAt"] is None


def test_edited_at_is_kept_when_comment_is_listed_hidden_and_unhidden(client, record_property):
    record_property("wi", "add-comment-editing#1.2")
    writer, owner, slug, comment = _setup(client)
    edited = _edit(client, owner, slug, comment["id"], "yeni metin")
    path = f"{_path(slug, comment['id'])}/hide"

    hidden = client.post(path, headers=writer)
    shown = client.delete(path, headers=writer)

    assert _time(edited["editedAt"])
    assert hidden.json()["comment"] == {**edited, "hidden": True}
    assert shown.json()["comment"] == edited
    assert _list(client, slug) == [edited]


# 1.3: endpoint ve kontroller


@pytest.mark.parametrize("body", ["yeni metin", "  iki\nsatır  ", "   ", "**x** <b>y</b>", "a" * 10000],
                         ids=["plain", "kept-as-sent", "only-spaces", "markup", "long"])
def test_put_comment_stores_body_as_sent(client, record_property, body):
    record_property("wi", "add-comment-editing#1.3")
    _, owner, slug, comment = _setup(client)

    edited = _edit(client, owner, slug, comment["id"], body)

    assert edited["body"] == body
    assert edited["id"] == comment["id"]
    assert edited["author"] == comment["author"]
    assert _list(client, slug) == [edited]


def test_put_comment_changes_only_the_target_comment(client, record_property):
    record_property("wi", "add-comment-editing#1.3")
    _, owner, slug, target = _setup(client)
    other = _comment(client, owner, slug, "öteki")

    edited = _edit(client, owner, slug, target["id"], "yeni metin")

    assert _list(client, slug) == [other, edited]


def test_article_author_can_edit_own_comment(client, record_property):
    record_property("wi", "add-comment-editing#1.3")
    writer = _register(client, "writer")
    slug = _article(client, writer)
    comment = _comment(client, writer, slug)

    assert _edit(client, writer, slug, comment["id"], "yeni metin")["body"] == "yeni metin"


@BAD_IDENTITY
@pytest.mark.parametrize("target", ["existing", "missing-comment", "non-numeric", "missing-article"])
def test_put_comment_checks_identity_first(client, record_property, target, headers, message):
    record_property("wi", "add-comment-editing#1.6")
    _, _, slug, comment = _setup(client)
    path = {
        "existing": _path(slug, comment["id"]),
        "missing-comment": _path(slug, comment["id"] + 1000),
        "non-numeric": _path(slug, "abc"),
        "missing-article": _path("no-such-article", comment["id"]),
    }[target]

    response = client.put(path, headers=headers, json={"comment": {"body": ""}})

    assert response.status_code == 401
    assert response.json() == {"errors": {"token": [message]}}
    assert _list(client, slug) == [comment]


@pytest.mark.parametrize("comment_id", ["1", "abc"], ids=["numeric", "non-numeric"])
def test_put_comment_checks_article_before_comment_and_fields(client, record_property, comment_id):
    record_property("wi", "add-comment-editing#1.6")
    headers = _register(client)

    response = client.put(_path("no-such-article", comment_id), headers=headers, json={"comment": {"body": ""}})

    assert response.status_code == 404
    assert response.json() == ARTICLE_NOT_FOUND


@pytest.mark.parametrize(
    "comment_id",
    [None, "abc", "1.5", "0", "-1", "2147483648", "9" * 5000],
    ids=["missing", "letters", "decimal", "zero", "negative", "above-int", "very-long"],
)
@pytest.mark.parametrize("requester", ["writer", "owner"])
def test_put_missing_comment_returns_not_found_before_fields(client, record_property, comment_id, requester):
    record_property("wi", "add-comment-editing#1.3")
    writer, owner, slug, comment = _setup(client)
    headers = writer if requester == "writer" else owner
    target = comment["id"] + 1000 if comment_id is None else comment_id

    response = client.put(_path(slug, target), headers=headers, json={"comment": {"body": ""}})

    assert response.status_code == 404
    assert response.json() == COMMENT_NOT_FOUND
    assert _list(client, slug) == [comment]


@pytest.mark.parametrize("requester", ["writer", "owner"])
def test_put_comment_through_another_article_returns_not_found(client, record_property, requester):
    record_property("wi", "add-comment-editing#1.3")
    writer, owner, slug, comment = _setup(client)
    other_slug = _article(client, writer)
    headers = writer if requester == "writer" else owner

    response = client.put(_path(other_slug, comment["id"]), headers=headers, json={"comment": {"body": "yeni"}})

    assert response.status_code == 404
    assert response.json() == COMMENT_NOT_FOUND
    assert _list(client, slug) == [comment]


@pytest.mark.parametrize("requester", ["article-author", "third-user"])
@pytest.mark.parametrize("body", ["yeni metin", ""], ids=["valid-body", "invalid-body"])
def test_put_comment_of_another_user_is_forbidden_before_fields(client, record_property, requester, body):
    record_property("wi", "add-comment-editing#1.6")
    writer, _, slug, comment = _setup(client)
    headers = writer if requester == "article-author" else _register(client, "third")

    response = client.put(_path(slug, comment["id"]), headers=headers, json={"comment": {"body": body}})

    assert response.status_code == 403
    assert response.json() == FORBIDDEN
    assert _list(client, slug) == [comment]


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (b'{"comment": {"body": ""}}', "can't be blank"),
        (b'{"comment": {"body": null}}', "can't be blank"),
        (b'{"comment": {}}', "can't be blank"),
        (b"{}", "can't be blank"),
        (b"", "can't be blank"),
        (b'{"comment": {"body": 5}}', "is invalid"),
        (b'{"comment": {"body": ["x"]}}', "is invalid"),
        (b'{"comment": {"body": "a\\u0000b"}}', "is invalid"),
        (b'{"comment": {"body": "\\ud800"}}', "is invalid"),
    ],
    ids=["empty", "null", "missing", "no-comment", "no-payload", "number", "list", "nul", "surrogate"],
)
def test_put_comment_with_invalid_body_changes_nothing(client, record_property, content, message):
    record_property("wi", "add-comment-editing#1.3")
    _, owner, slug, comment = _setup(client)

    response = client.put(
        _path(slug, comment["id"]), headers={**owner, "Content-Type": "application/json"}, content=content
    )

    assert response.status_code == 422
    assert response.json() == {"errors": {"body": [message]}}
    assert _list(client, slug) == [comment]


# 1.4: zaman damgaları ve değişmeyenler


def test_changed_body_writes_the_same_moment_to_edited_at_and_updated_at(client, record_property):
    record_property("wi", "add-comment-editing#1.4")
    _, owner, slug, comment = _setup(client)

    edited = _edit(client, owner, slug, comment["id"], "yeni metin")

    assert _time(edited["editedAt"]) > _time(comment["createdAt"])
    assert edited["updatedAt"] == edited["editedAt"]
    assert edited["createdAt"] == comment["createdAt"]
    assert _list(client, slug) == [edited]


def test_second_change_moves_edited_at_forward(client, record_property):
    record_property("wi", "add-comment-editing#1.4")
    _, owner, slug, comment = _setup(client)
    first = _edit(client, owner, slug, comment["id"], "bir")

    second = _edit(client, owner, slug, comment["id"], "iki")

    assert _time(second["editedAt"]) > _time(first["editedAt"])
    assert second["updatedAt"] == second["editedAt"]
    assert second["createdAt"] == comment["createdAt"]


@pytest.mark.parametrize("edited_before", [False, True], ids=["never-edited", "edited"])
def test_same_body_keeps_edited_at_and_updated_at(client, record_property, edited_before):
    record_property("wi", "add-comment-editing#1.4")
    _, owner, slug, comment = _setup(client)
    if edited_before:
        comment = _edit(client, owner, slug, comment["id"], "yeni metin")

    saved = _edit(client, owner, slug, comment["id"], comment["body"])

    assert saved == comment
    assert _list(client, slug) == [comment]


@pytest.mark.parametrize("hidden", [True, False], ids=["hidden", "visible"])
def test_edit_keeps_hidden(client, record_property, hidden):
    record_property("wi", "add-comment-editing#1.4")
    writer, owner, slug, comment = _setup(client)
    if hidden:
        assert client.post(f"{_path(slug, comment['id'])}/hide", headers=writer).status_code == 200

    edited = _edit(client, owner, slug, comment["id"], "yeni metin")

    assert edited["hidden"] is hidden
    assert _list(client, slug, writer) == [edited]
    assert _list(client, slug) == ([] if hidden else [edited])


def test_edit_keeps_comment_order(client, record_property):
    record_property("wi", "add-comment-editing#1.4")
    _, owner, slug, first = _setup(client)
    _comment(client, owner, slug, "ikinci")

    _edit(client, owner, slug, first["id"], "ilk düzeltildi")

    assert [comment["body"] for comment in _list(client, slug)] == ["ikinci", "ilk düzeltildi"]


def test_edit_leaves_notifications_unchanged(client, record_property):
    record_property("wi", "add-comment-editing#1.4")
    writer, owner, slug, comment = _setup(client)
    before = client.get("/api/notifications", headers=writer).json()

    _edit(client, owner, slug, comment["id"], "yeni metin")

    assert client.get("/api/notifications", headers=writer).json() == before


# 1.5: düzenleme sırasında silinen yorum


def test_comment_deleted_during_edit_returns_not_found(client, connection, record_property):
    record_property("wi", "add-comment-editing#1.5")
    _, owner, slug, comment = _setup(client)
    deleted = []
    # Yorumu yazan (`UPDATE`) ya da kilitleyen (`SELECT ... FOR UPDATE`) ilk sorgudan hemen önce siler.
    write_or_lock = re.compile(
        r"^\s*(UPDATE\s+comments\b|SELECT\b.*\bFROM\s+comments\b.*\bFOR\s+(NO\s+KEY\s+)?UPDATE\b)",
        re.IGNORECASE | re.DOTALL,
    )

    def delete_first(conn, cursor, statement, parameters, context, executemany):
        if not deleted and write_or_lock.search(statement):
            deleted.append(True)
            cursor.connection.execute("DELETE FROM comments WHERE id = %s", (comment["id"],))

    event.listen(connection, "before_cursor_execute", delete_first)
    try:
        response = client.put(_path(slug, comment["id"]), headers=owner, json={"comment": {"body": "yeni metin"}})
    finally:
        event.remove(connection, "before_cursor_execute", delete_first)

    assert response.status_code == 404
    assert response.json() == COMMENT_NOT_FOUND
    assert deleted == [True]
