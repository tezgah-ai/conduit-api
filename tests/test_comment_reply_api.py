"""`POST /api/articles/{slug}/comments/{id}/replies` ve `parentId` alanı."""
import pytest

PASSWORD = "jakejake"
ARTICLE_NOT_FOUND = {"errors": {"article": ["not found"]}}
COMMENT_NOT_FOUND = {"errors": {"comment": ["not found"]}}
IS_REPLY = {"errors": {"comment": ["is a reply"]}}
CLOSED = {"errors": {"comments": ["closed"]}}
BLOCKED = {"errors": {"comments": ["blocked"]}}


def _register(client, username):
    """Kullanıcıyı kaydeder ve `Authorization` header'ını döner."""
    user = {"username": username, "email": f"{username}@jake.jake", "password": PASSWORD}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _article(client, headers, **fields):
    article = {"title": "How to train your dragon", "description": "d", "body": "b", **fields}
    response = client.post("/api/articles", headers=headers, json={"article": article})
    assert response.status_code == 201
    return response.json()["article"]["slug"]


def _comment(client, headers, slug, body="yorum"):
    response = client.post(f"/api/articles/{slug}/comments", headers=headers, json={"comment": {"body": body}})
    assert response.status_code == 201
    return response.json()["comment"]


def _post_reply(client, headers, slug, comment_id, payload):
    return client.post(f"/api/articles/{slug}/comments/{comment_id}/replies", headers=headers, json=payload)


def _reply(client, headers, slug, comment_id, body="cevap"):
    response = _post_reply(client, headers, slug, comment_id, {"comment": {"body": body}})
    assert response.status_code == 201, response.text
    return response.json()["comment"]


def _list(client, slug, headers=None):
    response = client.get(f"/api/articles/{slug}/comments", headers=headers or {})
    assert response.status_code == 200
    return response.json()["comments"]


def _by_id(comments):
    return {comment["id"]: comment for comment in comments}


def _setup(client):
    """`writer`ın makalesinde `ali`nin yorumu ve `veli`: `(headers, slug, yorum)`."""
    headers = {name: _register(client, name) for name in ("writer", "ali", "veli")}
    slug = _article(client, headers["writer"])
    return headers, slug, _comment(client, headers["ali"], slug)


def _hide(client, headers, slug, comment_id):
    assert client.post(f"/api/articles/{slug}/comments/{comment_id}/hide", headers=headers).status_code == 200


def _close(client, headers, slug):
    assert client.post(f"/api/articles/{slug}/comment-lock", headers=headers).status_code == 200


def _block(client, headers, username):
    assert client.post(f"/api/profiles/{username}/block", headers=headers).status_code == 200


# 1.2: `parentId` alanı


def test_every_comment_response_has_parent_id(client, record_property):
    record_property("wi", "add-comment-replies#1.2")
    headers, slug, comment = _setup(client)
    reply = _reply(client, headers["veli"], slug, comment["id"])
    base = f"/api/articles/{slug}/comments"

    responses = {}
    for name, item, owner in (("top", comment, "ali"), ("reply", reply, "veli")):
        edit = client.put(f"{base}/{item['id']}", headers=headers[owner], json={"comment": {"body": "yeni"}})
        hide = client.post(f"{base}/{item['id']}/hide", headers=headers["writer"])
        show = client.delete(f"{base}/{item['id']}/hide", headers=headers["writer"])
        assert [edit.status_code, hide.status_code, show.status_code] == [200, 200, 200]
        responses[name] = [response.json()["comment"]["parentId"] for response in (edit, hide, show)]

    assert comment["parentId"] is None
    assert reply["parentId"] == comment["id"]
    assert responses == {"top": [None] * 3, "reply": [comment["id"]] * 3}
    listed = _by_id(_list(client, slug))
    assert listed[comment["id"]]["parentId"] is None
    assert listed[reply["id"]]["parentId"] == comment["id"]


# 1.3: cevap ekleme


def test_reply_returns_created_comment(client, record_property):
    record_property("wi", "add-comment-replies#1.3")
    headers, slug, comment = _setup(client)

    reply = _reply(client, headers["veli"], slug, comment["id"], "Katılıyorum")

    assert _by_id(_list(client, slug))[reply["id"]] == reply
    assert set(reply) == set(comment)
    assert reply["id"] != comment["id"]
    assert reply["body"] == "Katılıyorum"
    assert reply["parentId"] == comment["id"]
    assert reply["author"]["username"] == "veli"
    assert reply["author"]["following"] is False
    assert reply["hidden"] is False
    assert reply["editedAt"] is None


@pytest.mark.parametrize(
    ("headers", "message"),
    [({}, "is missing"), ({"Authorization": "Token abc.def.ghi"}, "is invalid")],
    ids=["no-header", "bad-token"],
)
@pytest.mark.parametrize("target", ["existing", "missing-comment", "missing-article"])
def test_reply_checks_identity_first(client, record_property, target, headers, message):
    record_property("wi", "add-comment-replies#1.3")
    _, slug, comment = _setup(client)
    article, comment_id = {
        "existing": (slug, comment["id"]),
        "missing-comment": (slug, "abc"),
        "missing-article": ("no-such-article", comment["id"]),
    }[target]

    response = _post_reply(client, headers, article, comment_id, {"comment": {"body": ""}})

    assert response.status_code == 401
    assert response.json() == {"errors": {"token": [message]}}
    assert _list(client, slug) == [comment]


def test_reply_to_missing_or_draft_article_returns_article_not_found(client, record_property):
    record_property("wi", "add-comment-replies#1.6")
    headers, _, comment = _setup(client)
    draft = _article(client, headers["writer"], title="taslak", draft=True)

    for slug in ("no-such-article", draft):
        for name in ("writer", "veli"):
            response = _post_reply(client, headers[name], slug, comment["id"], {"comment": {"body": ""}})

            assert response.status_code == 404
            assert response.json() == ARTICLE_NOT_FOUND


@pytest.mark.parametrize(
    ("closed", "blocked", "expected"),
    [(True, False, CLOSED), (False, True, BLOCKED), (True, True, CLOSED)],
    ids=["closed", "blocked", "closed-and-blocked"],
)
@pytest.mark.parametrize("target", ["existing", "missing-comment", "reply"])
def test_closed_and_blocked_are_checked_before_comment_and_body(
    client, record_property, closed, blocked, expected, target
):
    record_property("wi", "add-comment-replies#1.6")
    headers, slug, comment = _setup(client)
    reply = _reply(client, headers["ali"], slug, comment["id"])
    if blocked:
        _block(client, headers["writer"], "veli")
    if closed:
        _close(client, headers["writer"], slug)
    comment_id = {"existing": comment["id"], "missing-comment": "abc", "reply": reply["id"]}[target]

    response = _post_reply(client, headers["veli"], slug, comment_id, {"comment": {"body": ""}})

    assert response.status_code == 403
    assert response.json() == expected
    assert len(_list(client, slug)) == 2


@pytest.mark.parametrize(
    "comment_id",
    ["abc", "1.5", "-1", "0", "2147483648", "9" * 5000],
    ids=["letters", "decimal", "negative", "zero", "above-int", "very-long"],
)
def test_reply_to_invalid_comment_id_returns_not_found(client, record_property, comment_id):
    record_property("wi", "add-comment-replies#1.3")
    headers, slug, comment = _setup(client)

    response = _post_reply(client, headers["veli"], slug, comment_id, {"comment": {"body": ""}})

    assert response.status_code == 404
    assert response.json() == COMMENT_NOT_FOUND
    assert _list(client, slug) == [comment]


def test_reply_through_another_article_returns_not_found(client, record_property):
    record_property("wi", "add-comment-replies#1.3")
    headers, slug, comment = _setup(client)
    other = _article(client, headers["writer"], title="öteki")

    response = _post_reply(client, headers["veli"], other, comment["id"], {"comment": {"body": "x"}})

    assert response.status_code == 404
    assert response.json() == COMMENT_NOT_FOUND
    assert _list(client, other) == []
    assert _list(client, slug) == [comment]


@pytest.mark.parametrize("target", ["comment", "reply"])
def test_third_user_cannot_reply_to_hidden_comment(client, record_property, target):
    """Görülemeyen cevap için de 404 döner: `is a reply` kontrolünden önce gelir."""
    record_property("wi", "add-comment-replies#1.6")
    headers, slug, comment = _setup(client)
    reply = _reply(client, headers["ali"], slug, comment["id"])
    item = comment if target == "comment" else reply
    _hide(client, headers["writer"], slug, item["id"])

    response = _post_reply(client, headers["veli"], slug, item["id"], {"comment": {"body": ""}})

    assert response.status_code == 404
    assert response.json() == COMMENT_NOT_FOUND
    assert len(_list(client, slug, headers["writer"])) == 2


@pytest.mark.parametrize("replier", ["writer", "ali"], ids=["article-author", "comment-owner"])
def test_user_who_sees_hidden_comment_can_reply(client, record_property, replier):
    record_property("wi", "add-comment-replies#1.3")
    headers, slug, comment = _setup(client)
    _hide(client, headers["writer"], slug, comment["id"])

    reply = _reply(client, headers[replier], slug, comment["id"])

    assert reply["parentId"] == comment["id"]
    assert reply["hidden"] is False


@pytest.mark.parametrize("body", ["x", ""], ids=["valid-body", "invalid-body"])
def test_reply_to_reply_is_rejected_before_fields(client, record_property, body):
    record_property("wi", "add-comment-replies#1.3")
    headers, slug, comment = _setup(client)
    reply = _reply(client, headers["veli"], slug, comment["id"])

    response = _post_reply(client, headers["ali"], slug, reply["id"], {"comment": {"body": body}})

    assert response.status_code == 422
    assert response.json() == IS_REPLY
    assert len(_list(client, slug)) == 2


@pytest.mark.parametrize(
    ("payload", "message"),
    [
        ({"comment": {"body": ""}}, "can't be blank"),
        ({"comment": {"body": None}}, "can't be blank"),
        ({"comment": {}}, "can't be blank"),
        (None, "can't be blank"),
        ({"comment": {"body": 5}}, "is invalid"),
        ({"comment": {"body": "shit"}}, "contains profanity"),
    ],
    ids=["empty", "null", "missing", "no-payload", "number", "profanity"],
)
def test_reply_with_invalid_body_creates_nothing(client, record_property, payload, message):
    record_property("wi", "add-comment-replies#1.3")
    headers, slug, comment = _setup(client)

    response = _post_reply(client, headers["veli"], slug, comment["id"], payload)

    assert response.status_code == 422
    assert response.json() == {"errors": {"body": [message]}}
    assert _list(client, slug) == [comment]


# Üst yorum gizlenince ya da silinince cevaplar


def test_hiding_parent_does_not_hide_reply(client, record_property):
    record_property("wi", "add-comment-replies#1.6")
    headers, slug, comment = _setup(client)
    reply = _reply(client, headers["veli"], slug, comment["id"])

    _hide(client, headers["writer"], slug, comment["id"])

    assert _list(client, slug) == [reply]


@pytest.mark.parametrize("deleter", ["ali", "writer"], ids=["owner", "article-author"])
def test_deleting_parent_keeps_replies_without_parent(client, record_property, deleter):
    record_property("wi", "add-comment-replies#1.6")
    headers, slug, comment = _setup(client)
    first = _reply(client, headers["veli"], slug, comment["id"], "bir")
    second = _reply(client, headers["ali"], slug, comment["id"], "iki")

    response = client.delete(f"/api/articles/{slug}/comments/{comment['id']}", headers=headers[deleter])

    assert response.status_code == 204
    assert _by_id(_list(client, slug)) == {
        first["id"]: {**first, "parentId": None},
        second["id"]: {**second, "parentId": None},
    }


def test_deleting_parent_owner_account_keeps_reply(client, record_property):
    record_property("wi", "add-comment-replies#1.6")
    headers, slug, comment = _setup(client)
    reply = _reply(client, headers["veli"], slug, comment["id"])

    response = client.request("DELETE", "/api/user", headers=headers["ali"], json={"user": {"password": PASSWORD}})

    assert response.status_code == 204
    assert _list(client, slug) == [{**reply, "parentId": None}]


def test_deleting_article_with_replies_succeeds(client, record_property):
    record_property("wi", "add-comment-replies#1.1")
    headers, slug, comment = _setup(client)
    _reply(client, headers["veli"], slug, comment["id"])

    response = client.delete(f"/api/articles/{slug}", headers=headers["writer"])

    assert response.status_code == 204
