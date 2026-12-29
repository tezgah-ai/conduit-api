"""Yorum uzunluk sınırı: yorum ekleme, cevap, düzenleme ve sınırdan uzun eski yorumlar."""
import pytest
from sqlalchemy import update

from conduit.core.errors import ApiError

LIMIT = 5000
TOO_LONG = ["is too long (maximum is 5000 characters)"]
TOO_LONG_ERROR = {"errors": {"body": TOO_LONG}}
# Sınırdan uzun eski yorumun metni: veritabanına doğrudan yazılır.
OLD_BODY = "a" * 6000


def _register(client, username):
    """Kullanıcıyı kaydeder ve `Authorization` header'ını döner."""
    user = {"username": username, "email": f"{username}@jake.jake", "password": "jakejake"}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _article(client, headers):
    article = {"title": "How to train your dragon", "description": "d", "body": "b"}
    response = client.post("/api/articles", headers=headers, json={"article": article})
    assert response.status_code == 201
    return response.json()["article"]["slug"]


def _post(client, headers, slug, body):
    return client.post(f"/api/articles/{slug}/comments", headers=headers, json={"comment": {"body": body}})


def _path(slug, comment_id):
    return f"/api/articles/{slug}/comments/{comment_id}"


def _reply(client, headers, slug, comment_id, body):
    return client.post(f"{_path(slug, comment_id)}/replies", headers=headers, json={"comment": {"body": body}})


def _put(client, headers, slug, comment_id, body):
    return client.put(_path(slug, comment_id), headers=headers, json={"comment": {"body": body}})


def _list(client, slug, headers=None):
    response = client.get(f"/api/articles/{slug}/comments", headers=headers or {})
    assert response.status_code == 200
    return response.json()["comments"]


def _setup(client):
    """`writer`ın makalesinde `ali`nin kısa yorumu ve `veli`: `(headers, slug, yorum)`."""
    headers = {name: _register(client, name) for name in ("writer", "ali", "veli")}
    slug = _article(client, headers["writer"])
    response = _post(client, headers["ali"], slug, "kısa")
    assert response.status_code == 201
    return headers, slug, response.json()["comment"]


def _old_comment(client, connection):
    """`_setup`; yorumun metni veritabanında sınırdan uzun yapılır. Dönen yorum listedeki halidir."""
    from conduit.models.comment import Comment

    headers, slug, comment = _setup(client)
    connection.execute(update(Comment).where(Comment.id == comment["id"]).values(body=OLD_BODY))
    (listed,) = _list(client, slug)
    return headers, slug, listed


# 1.1: doğrulama


@pytest.mark.parametrize(
    "body",
    ["a" * LIMIT, "😀" * LIMIT, " " + "a" * (LIMIT - 2) + "\n"],
    ids=["ascii", "emoji", "edge-whitespace"],
)
def test_comment_validation_accepts_body_at_limit(record_property, body):
    record_property("wi", "limit-comment-length#1.1")
    from conduit.services.validation import validate_comment_create

    assert validate_comment_create({"comment": {"body": body}}) == {"body": body}


@pytest.mark.parametrize(
    "body",
    [
        "a" * (LIMIT + 1),
        "😀" * (LIMIT + 1),
        " " + "a" * (LIMIT - 1) + "\n",
        " " * (LIMIT + 1),
        # Birleşik karakterin her code point'i ayrı sayılır.
        "e\u0301" * (LIMIT // 2 + 1),
    ],
    ids=["ascii", "emoji", "edge-whitespace", "only-spaces", "combining"],
)
def test_comment_validation_rejects_body_over_limit(record_property, body):
    record_property("wi", "limit-comment-length#1.1")
    from conduit.services.validation import validate_comment_create

    with pytest.raises(ApiError) as raised:
        validate_comment_create({"comment": {"body": body}})

    assert raised.value.status_code == 422
    assert raised.value.errors == {"body": TOO_LONG}


@pytest.mark.parametrize(
    ("body", "errors"),
    [
        ("a" * (LIMIT + 1) + "\x00", ["is invalid"]),
        (["x"] * (LIMIT + 1), ["is invalid"]),
        ("shit " + "a" * LIMIT, TOO_LONG),
        ("a" * LIMIT + " shit", TOO_LONG),
    ],
    ids=["long-nul", "long-list", "profanity-first", "profanity-last"],
)
def test_comment_validation_checks_type_then_length_then_profanity(record_property, body, errors):
    record_property("wi", "limit-comment-length#1.1")
    from conduit.services.validation import validate_comment_create

    with pytest.raises(ApiError) as raised:
        validate_comment_create({"comment": {"body": body}})

    assert raised.value.status_code == 422
    assert raised.value.errors == {"body": errors}


# 1.2: endpoint'ler


@pytest.mark.parametrize(
    "body",
    ["a" * LIMIT, "😀" * LIMIT, " " + "a" * (LIMIT - 2) + "\n"],
    ids=["ascii", "emoji", "edge-whitespace"],
)
def test_post_comment_at_limit_is_stored_as_sent(client, record_property, body):
    record_property("wi", "limit-comment-length#1.2")
    headers = _register(client, "ali")
    slug = _article(client, headers)

    response = _post(client, headers, slug, body)

    assert response.status_code == 201
    assert response.json()["comment"]["body"] == body
    assert [comment["body"] for comment in _list(client, slug)] == [body]


@pytest.mark.parametrize(
    "body",
    ["a" * (LIMIT + 1), "😀" * (LIMIT + 1), " " + "a" * (LIMIT - 1) + "\n", "shit " + "a" * LIMIT],
    ids=["ascii", "emoji", "edge-whitespace", "profanity"],
)
def test_post_comment_over_limit_is_rejected(client, record_property, body):
    record_property("wi", "limit-comment-length#1.2")
    headers = _register(client, "ali")
    slug = _article(client, headers)

    response = _post(client, headers, slug, body)

    assert response.status_code == 422
    assert response.json() == TOO_LONG_ERROR
    assert _list(client, slug) == []


@pytest.mark.parametrize("body", ["a" * (LIMIT + 1), "shit " + "a" * LIMIT], ids=["plain", "profanity"])
def test_reply_over_limit_is_rejected(client, record_property, body):
    record_property("wi", "limit-comment-length#1.2")
    headers, slug, comment = _setup(client)

    response = _reply(client, headers["veli"], slug, comment["id"], body)

    assert response.status_code == 422
    assert response.json() == TOO_LONG_ERROR
    assert _list(client, slug) == [comment]


def test_reply_at_limit_is_created(client, record_property):
    record_property("wi", "limit-comment-length#1.2")
    headers, slug, comment = _setup(client)

    response = _reply(client, headers["veli"], slug, comment["id"], "a" * LIMIT)

    assert response.status_code == 201
    assert response.json()["comment"]["body"] == "a" * LIMIT


@pytest.mark.parametrize("body", ["a" * (LIMIT + 1), "shit " + "a" * LIMIT], ids=["plain", "profanity"])
def test_edit_over_limit_is_rejected_and_comment_is_unchanged(client, record_property, body):
    record_property("wi", "limit-comment-length#1.2")
    headers, slug, comment = _setup(client)

    response = _put(client, headers["ali"], slug, comment["id"], body)

    assert response.status_code == 422
    assert response.json() == TOO_LONG_ERROR
    assert _list(client, slug) == [comment]


def test_edit_at_limit_is_saved(client, record_property):
    record_property("wi", "limit-comment-length#1.2")
    headers, slug, comment = _setup(client)

    response = _put(client, headers["ali"], slug, comment["id"], "😀" * LIMIT)

    assert response.status_code == 200
    assert response.json()["comment"]["body"] == "😀" * LIMIT


# 1.3: veritabanındaki sınırdan uzun eski yorum


def test_old_long_comment_is_listed_in_full(client, connection, record_property):
    record_property("wi", "limit-comment-length#1.3")
    _, slug, comment = _old_comment(client, connection)

    assert comment["body"] == OLD_BODY
    assert _list(client, slug) == [comment]


def test_old_long_comment_can_be_hidden(client, connection, record_property):
    record_property("wi", "limit-comment-length#1.3")
    headers, slug, comment = _old_comment(client, connection)

    response = client.post(f"{_path(slug, comment['id'])}/hide", headers=headers["writer"])

    assert response.status_code == 200
    assert response.json()["comment"]["hidden"] is True
    assert response.json()["comment"]["body"] == OLD_BODY


def test_old_long_comment_can_be_liked(client, connection, record_property):
    record_property("wi", "limit-comment-length#1.3")
    headers, slug, comment = _old_comment(client, connection)

    response = client.post(f"{_path(slug, comment['id'])}/like", headers=headers["veli"])

    assert response.status_code == 200
    assert response.json()["comment"]["likesCount"] == 1
    assert response.json()["comment"]["body"] == OLD_BODY


def test_old_long_comment_can_be_replied_to(client, connection, record_property):
    record_property("wi", "limit-comment-length#1.3")
    headers, slug, comment = _old_comment(client, connection)

    response = _reply(client, headers["veli"], slug, comment["id"], "cevap")

    assert response.status_code == 201
    assert response.json()["comment"]["parentId"] == comment["id"]


def test_old_long_comment_can_be_deleted(client, connection, record_property):
    record_property("wi", "limit-comment-length#1.3")
    headers, slug, comment = _old_comment(client, connection)

    response = client.delete(_path(slug, comment["id"]), headers=headers["ali"])

    assert response.status_code == 204
    assert _list(client, slug) == []


@pytest.mark.parametrize("body", [OLD_BODY, OLD_BODY + "a", "b" * (LIMIT + 1)], ids=["same", "longer", "other-long"])
def test_old_long_comment_cannot_be_saved_with_long_body(client, connection, record_property, body):
    record_property("wi", "limit-comment-length#1.3")
    headers, slug, comment = _old_comment(client, connection)

    response = _put(client, headers["ali"], slug, comment["id"], body)

    assert response.status_code == 422
    assert response.json() == TOO_LONG_ERROR
    assert _list(client, slug) == [comment]


def test_old_long_comment_can_be_shortened_to_limit(client, connection, record_property):
    record_property("wi", "limit-comment-length#1.3")
    headers, slug, comment = _old_comment(client, connection)

    response = _put(client, headers["ali"], slug, comment["id"], "a" * LIMIT)

    assert response.status_code == 200
    assert response.json()["comment"]["body"] == "a" * LIMIT
    assert [item["body"] for item in _list(client, slug)] == ["a" * LIMIT]
