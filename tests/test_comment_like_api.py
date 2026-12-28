"""`POST` ve `DELETE /api/articles/{slug}/comments/{id}/like`, `likesCount` ve `liked` alanları."""
import pytest
from sqlalchemy import event

PASSWORD = "jakejake"
ARTICLE_NOT_FOUND = {"errors": {"article": ["not found"]}}
COMMENT_NOT_FOUND = {"errors": {"comment": ["not found"]}}
FORBIDDEN = {"errors": {"comment": ["forbidden"]}}
METHODS = pytest.mark.parametrize("method", ["POST", "DELETE"])


def _register(client, username):
    """Kullanıcıyı kaydeder ve `Authorization` header'ını döner."""
    user = {"username": username, "email": f"{username}@jake.jake", "password": PASSWORD}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _article(client, headers, title="How to train your dragon", **fields):
    article = {"title": title, "description": "d", "body": "b", **fields}
    response = client.post("/api/articles", headers=headers, json={"article": article})
    assert response.status_code == 201
    return response.json()["article"]["slug"]


def _comment(client, headers, slug, body="yorum"):
    response = client.post(f"/api/articles/{slug}/comments", headers=headers, json={"comment": {"body": body}})
    assert response.status_code == 201
    return response.json()["comment"]


def _reply(client, headers, slug, comment_id):
    url = f"/api/articles/{slug}/comments/{comment_id}/replies"
    response = client.post(url, headers=headers, json={"comment": {"body": "cevap"}})
    assert response.status_code == 201
    return response.json()["comment"]


def _list(client, slug, headers=None):
    response = client.get(f"/api/articles/{slug}/comments", headers=headers or {})
    assert response.status_code == 200
    return response.json()["comments"]


def _like_request(client, method, slug, comment_id, headers=None):
    return client.request(method, f"/api/articles/{slug}/comments/{comment_id}/like", headers=headers or {})


def _like(client, headers, slug, comment_id, method="POST"):
    response = _like_request(client, method, slug, comment_id, headers)
    assert response.status_code == 200, response.text
    return response.json()["comment"]


def _likes(comment):
    return comment["likesCount"], comment["liked"]


def _setup(client):
    """`writer`ın makalesinde `ali`nin yorumu, `veli` ve `ayse`: `(headers, slug, yorum)`."""
    headers = {name: _register(client, name) for name in ("writer", "ali", "veli", "ayse")}
    slug = _article(client, headers["writer"])
    return headers, slug, _comment(client, headers["ali"], slug)


# 1.2: endpoint'ler


def test_like_and_unlike_return_updated_comment_and_are_idempotent(client, record_property):
    record_property("wi", "add-comment-likes#1.2")
    headers, slug, comment = _setup(client)

    first = _like(client, headers["veli"], slug, comment["id"])
    again = _like(client, headers["veli"], slug, comment["id"])
    removed = _like(client, headers["veli"], slug, comment["id"], "DELETE")
    removed_again = _like(client, headers["veli"], slug, comment["id"], "DELETE")

    assert first == again == {**comment, "likesCount": 1, "liked": True}
    assert removed == removed_again == {**comment, "likesCount": 0, "liked": False}
    assert _list(client, slug) == [comment]


def test_unlike_removes_only_own_like(client, record_property):
    record_property("wi", "add-comment-likes#1.2")
    headers, slug, comment = _setup(client)
    _like(client, headers["veli"], slug, comment["id"])
    _like(client, headers["ayse"], slug, comment["id"])

    removed = _like(client, headers["veli"], slug, comment["id"], "DELETE")

    assert _likes(removed) == (1, False)
    assert [_likes(item) for item in _list(client, slug, headers["ayse"])] == [(1, True)]


def test_reply_can_be_liked_without_liking_parent(client, record_property):
    record_property("wi", "add-comment-likes#1.2")
    headers, slug, comment = _setup(client)
    reply = _reply(client, headers["veli"], slug, comment["id"])

    liked = _like(client, headers["ali"], slug, reply["id"])

    assert (liked["id"], liked["parentId"], _likes(liked)) == (reply["id"], comment["id"], (1, True))
    listed = {item["id"]: item["likesCount"] for item in _list(client, slug)}
    assert listed == {comment["id"]: 0, reply["id"]: 1}


@METHODS
@pytest.mark.parametrize(
    ("headers", "message"),
    [({}, "is missing"), ({"Authorization": "Token abc.def.ghi"}, "is invalid")],
    ids=["no-header", "bad-token"],
)
@pytest.mark.parametrize("exists", [True, False], ids=["existing", "missing"])
def test_like_checks_identity_first(client, record_property, method, headers, message, exists):
    record_property("wi", "add-comment-likes#1.2")
    _, slug, comment = _setup(client)

    response = _like_request(client, method, slug if exists else "no-such-article", comment["id"], headers)

    assert response.status_code == 401
    assert response.json() == {"errors": {"token": [message]}}
    assert [item["likesCount"] for item in _list(client, slug)] == [0]


@METHODS
def test_like_of_missing_article_or_draft_is_not_found(client, record_property, method):
    record_property("wi", "add-comment-likes#1.2")
    headers, _, comment = _setup(client)
    draft = _article(client, headers["writer"], "taslak", draft=True)

    for slug in ("no-such-article", draft):
        response = _like_request(client, method, slug, comment["id"], headers["writer"])

        assert response.status_code == 404
        assert response.json() == ARTICLE_NOT_FOUND


@METHODS
@pytest.mark.parametrize("comment_id", ["other-article", "abc", "0", "-1", "2147483648", "9" * 40])
def test_like_of_comment_not_in_article_is_not_found(client, record_property, method, comment_id):
    record_property("wi", "add-comment-likes#1.2")
    headers, slug, comment = _setup(client)
    if comment_id == "other-article":
        slug, comment_id = _article(client, headers["writer"], "öteki"), comment["id"]

    response = _like_request(client, method, slug, comment_id, headers["veli"])

    assert response.status_code == 404
    assert response.json() == COMMENT_NOT_FOUND


@METHODS
def test_own_comment_cannot_be_liked(client, record_property, method):
    record_property("wi", "add-comment-likes#1.2")
    headers, slug, comment = _setup(client)
    _like(client, headers["veli"], slug, comment["id"])

    response = _like_request(client, method, slug, comment["id"], headers["ali"])

    assert response.status_code == 403
    assert response.json() == FORBIDDEN
    assert [_likes(item) for item in _list(client, slug, headers["ali"])] == [(1, False)]


def test_hidden_comment_is_checked_for_visibility_before_ownership(client, record_property):
    record_property("wi", "add-comment-likes#1.2")
    headers, slug, comment = _setup(client)
    hidden = client.post(f"/api/articles/{slug}/comments/{comment['id']}/hide", headers=headers["writer"])
    assert hidden.status_code == 200

    stranger = _like_request(client, "POST", slug, comment["id"], headers["veli"])
    owner = _like_request(client, "POST", slug, comment["id"], headers["ali"])
    author = _like_request(client, "POST", slug, comment["id"], headers["writer"])

    assert (stranger.status_code, stranger.json()) == (404, COMMENT_NOT_FOUND)
    assert (owner.status_code, owner.json()) == (403, FORBIDDEN)
    assert author.status_code == 200
    assert _likes(author.json()["comment"]) == (1, True)


def test_closed_comments_and_blocks_do_not_prevent_likes_and_nothing_is_notified(client, record_property):
    record_property("wi", "add-comment-likes#1.2")
    headers, slug, comment = _setup(client)
    before = client.get("/api/notifications", headers=headers["ali"]).json()["notificationsCount"]
    assert client.post(f"/api/articles/{slug}/comment-lock", headers=headers["writer"]).status_code == 200
    assert client.post("/api/profiles/veli/block", headers=headers["writer"]).status_code == 200
    assert client.post("/api/profiles/veli/block", headers=headers["ali"]).status_code == 200

    liked = _like(client, headers["veli"], slug, comment["id"])

    assert _likes(liked) == (1, True)
    after = client.get("/api/notifications", headers=headers["ali"]).json()["notificationsCount"]
    assert after == before


def test_like_response_tells_whether_viewer_follows_author(client, record_property):
    record_property("wi", "add-comment-likes#1.2")
    headers, slug, comment = _setup(client)
    assert client.post("/api/profiles/ali/follow", headers=headers["veli"]).status_code == 200

    liked = _like(client, headers["veli"], slug, comment["id"])
    removed = _like(client, headers["veli"], slug, comment["id"], "DELETE")

    assert liked["author"]["following"] is True
    assert removed["author"]["following"] is True


# 1.3: bütün Comment cevaplarında `likesCount` ve `liked`


def test_new_comment_and_reply_have_no_likes(client, record_property):
    record_property("wi", "add-comment-likes#1.3")
    headers, slug, comment = _setup(client)

    reply = _reply(client, headers["veli"], slug, comment["id"])

    assert _likes(comment) == (0, False)
    assert _likes(reply) == (0, False)


def test_list_shows_count_to_everyone_and_liked_only_to_likers(client, record_property):
    record_property("wi", "add-comment-likes#1.3")
    headers, slug, comment = _setup(client)
    _like(client, headers["veli"], slug, comment["id"])
    _like(client, headers["ayse"], slug, comment["id"])

    assert [_likes(item) for item in _list(client, slug, headers["veli"])] == [(2, True)]
    assert [_likes(item) for item in _list(client, slug, headers["writer"])] == [(2, False)]
    assert [_likes(item) for item in _list(client, slug)] == [(2, False)]


def test_edit_hide_and_unhide_responses_keep_likes(client, record_property):
    record_property("wi", "add-comment-likes#1.3")
    headers, slug, comment = _setup(client)
    url = f"/api/articles/{slug}/comments/{comment['id']}"
    _like(client, headers["veli"], slug, comment["id"])
    _like(client, headers["writer"], slug, comment["id"])

    edit = client.put(url, headers=headers["ali"], json={"comment": {"body": "yeni"}})
    hide = client.post(f"{url}/hide", headers=headers["writer"])
    show = client.delete(f"{url}/hide", headers=headers["writer"])

    assert [edit.status_code, hide.status_code, show.status_code] == [200, 200, 200]
    assert _likes(edit.json()["comment"]) == (2, False)
    assert _likes(hide.json()["comment"]) == (2, True)
    assert _likes(show.json()["comment"]) == (2, True)


def test_like_does_not_change_edit_times(client, record_property):
    record_property("wi", "add-comment-likes#1.3")
    headers, slug, comment = _setup(client)
    url = f"/api/articles/{slug}/comments/{comment['id']}"
    response = client.put(url, headers=headers["ali"], json={"comment": {"body": "yeni"}})
    assert response.status_code == 200
    edited = response.json()["comment"]

    liked = _like(client, headers["veli"], slug, comment["id"])

    assert (liked["updatedAt"], liked["editedAt"]) == (edited["updatedAt"], edited["editedAt"])


@pytest.mark.parametrize("viewer", [None, "veli"], ids=["anonymous", "signed-in"])
def test_list_query_count_does_not_grow_with_comments(client, connection, record_property, viewer):
    record_property("wi", "add-comment-likes#1.3")
    headers, slug, comment = _setup(client)
    _like(client, headers["veli"], slug, comment["id"])

    def measure():
        statements = []

        def count(conn, cursor, statement, parameters, context, executemany):
            statements.append(statement)

        event.listen(connection, "before_cursor_execute", count)
        try:
            listed = _list(client, slug, headers.get(viewer))
        finally:
            event.remove(connection, "before_cursor_execute", count)
        return len(statements), sorted(item["likesCount"] for item in listed)

    one_count, one = measure()
    for _ in range(4):
        added = _comment(client, headers["ali"], slug)
        _like(client, headers["veli"], slug, added["id"])
        _like(client, headers["ayse"], slug, added["id"])

    many_count, many = measure()

    assert one == [1]
    assert many == [1, 2, 2, 2, 2]
    assert many_count <= one_count


# 1.6: çöp kutusundaki makale


@METHODS
def test_like_of_trashed_article_is_not_found_and_restore_keeps_likes(client, record_property, method):
    record_property("wi", "add-comment-likes#1.6")
    headers, slug, comment = _setup(client)
    _like(client, headers["veli"], slug, comment["id"])
    assert client.delete(f"/api/articles/{slug}", headers=headers["writer"]).status_code == 204

    response = _like_request(client, method, slug, comment["id"], headers["veli"])

    assert response.status_code == 404
    assert response.json() == ARTICLE_NOT_FOUND

    restored = client.post(f"/api/user/deleted-articles/{slug}/restore", headers=headers["writer"])
    assert restored.status_code == 200
    assert [_likes(item) for item in _list(client, slug, headers["veli"])] == [(1, True)]
