"""Yazarın seçimi: `/api/articles/{slug}/comments/{id}/pick`, `picked` alanı ve `pick` bildirimi."""
import pytest

PASSWORD = "jakejake"
TITLE = "How to train your dragon"
ARTICLE_NOT_FOUND = {"errors": {"article": ["not found"]}}
COMMENT_NOT_FOUND = {"errors": {"comment": ["not found"]}}
FORBIDDEN = {"errors": {"comment": ["forbidden"]}}
IS_REPLY = {"errors": {"comment": ["is a reply"]}}
IS_HIDDEN = {"errors": {"comment": ["is hidden"]}}
BAD_TOKEN = {"Authorization": "Token abc.def.ghi"}
METHODS = pytest.mark.parametrize("method", ["POST", "DELETE"], ids=["pick", "unpick"])


def _register(client, username):
    """Kullanıcıyı kaydeder ve `Authorization` header'ını döner."""
    user = {"username": username, "email": f"{username}@jake.jake", "password": PASSWORD}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _article(client, headers, **fields):
    article = {"title": TITLE, "description": "d", "body": "b", **fields}
    response = client.post("/api/articles", headers=headers, json={"article": article})
    assert response.status_code == 201
    return response.json()["article"]["slug"]


def _comment(client, headers, slug, body="yorum"):
    response = client.post(f"/api/articles/{slug}/comments", headers=headers, json={"comment": {"body": body}})
    assert response.status_code == 201
    return response.json()["comment"]


def _reply(client, headers, slug, comment_id, body="cevap"):
    path = f"/api/articles/{slug}/comments/{comment_id}/replies"
    response = client.post(path, headers=headers, json={"comment": {"body": body}})
    assert response.status_code == 201, response.text
    return response.json()["comment"]


def _list(client, slug, headers=None):
    response = client.get(f"/api/articles/{slug}/comments", headers=headers or {})
    assert response.status_code == 200
    return response.json()["comments"]


def _picked(client, slug, headers=None):
    """Listede `picked` alanı `true` olan yorumların id'leri."""
    return [comment["id"] for comment in _list(client, slug, headers) if comment["picked"] is True]


def _path(slug, comment_id):
    return f"/api/articles/{slug}/comments/{comment_id}/pick"


def _pick(client, headers, slug, comment_id, method="POST"):
    """İsteğin başarılı olduğunu doğrular ve dönen Comment'i verir."""
    response = client.request(method, _path(slug, comment_id), headers=headers)
    assert response.status_code == 200, response.text
    return response.json()["comment"]


def _unpick(client, headers, slug, comment_id):
    return _pick(client, headers, slug, comment_id, "DELETE")


def _hide(client, headers, slug, comment_id, method="POST"):
    response = client.request(method, f"/api/articles/{slug}/comments/{comment_id}/hide", headers=headers)
    assert response.status_code == 200
    return response.json()["comment"]


def _setup(client):
    """`writer`ın makalesinde `ali`nin ve `veli`nin yorumu: `(headers, slug, ilk yorum, ikinci yorum)`."""
    headers = {name: _register(client, name) for name in ("writer", "ali", "veli")}
    slug = _article(client, headers["writer"])
    first = _comment(client, headers["ali"], slug, "ilk")
    second = _comment(client, headers["veli"], slug, "ikinci")
    return headers, slug, first, second


def _notifications(client, headers):
    response = client.get("/api/notifications", headers=headers)
    assert response.status_code == 200
    return response.json()


def _pick_notifications(client, headers):
    return [item for item in _notifications(client, headers)["notifications"] if item["type"] == "pick"]


# 1.2: seçme ve kaldırma


def test_pick_and_unpick_return_the_comment_with_only_picked_changed(client, record_property):
    record_property("wi", "add-featured-comment#1.2")
    headers, slug, first, second = _setup(client)

    picked = _pick(client, headers["writer"], slug, first["id"])
    listed = _list(client, slug)
    unpicked = _unpick(client, headers["writer"], slug, first["id"])

    assert picked == {**first, "picked": True}
    assert listed == [second, picked]
    assert unpicked == {**first, "picked": False}
    assert _list(client, slug) == [second, first]


def test_picking_another_comment_moves_the_pick(client, record_property):
    record_property("wi", "add-featured-comment#1.2")
    headers, slug, first, second = _setup(client)
    _pick(client, headers["writer"], slug, first["id"])

    _pick(client, headers["writer"], slug, second["id"])

    assert _picked(client, slug) == [second["id"]]


def test_pick_of_one_article_does_not_change_another_article(client, record_property):
    record_property("wi", "add-featured-comment#1.2")
    headers, slug, first, _ = _setup(client)
    other_slug = _article(client, headers["writer"])
    other = _comment(client, headers["ali"], other_slug)
    _pick(client, headers["writer"], slug, first["id"])

    _pick(client, headers["writer"], other_slug, other["id"])

    assert _picked(client, slug) == [first["id"]]
    assert _picked(client, other_slug) == [other["id"]]


def test_repeated_requests_and_unpick_of_unpicked_comment(client, record_property):
    record_property("wi", "add-featured-comment#1.2")
    headers, slug, first, second = _setup(client)
    writer = headers["writer"]

    once = _pick(client, writer, slug, first["id"])
    twice = _pick(client, writer, slug, first["id"])
    other = _unpick(client, writer, slug, second["id"])

    assert once == twice == {**first, "picked": True}
    assert other == {**second, "picked": False}
    assert _picked(client, slug) == [first["id"]]

    removed = _unpick(client, writer, slug, first["id"])
    removed_again = _unpick(client, writer, slug, first["id"])

    assert removed == removed_again == {**first, "picked": False}


def test_article_author_can_pick_own_comment(client, record_property):
    record_property("wi", "add-featured-comment#1.2")
    writer = _register(client, "writer")
    slug = _article(client, writer)
    comment = _comment(client, writer, slug)

    assert _pick(client, writer, slug, comment["id"]) == {**comment, "picked": True}


@METHODS
@pytest.mark.parametrize(
    ("auth", "message"), [({}, "is missing"), (BAD_TOKEN, "is invalid")], ids=["no-header", "bad-token"]
)
@pytest.mark.parametrize("target", ["existing", "missing-comment", "missing-article"])
def test_pick_checks_identity_first(client, record_property, method, auth, message, target):
    record_property("wi", "add-featured-comment#1.2")
    headers, slug, first, _ = _setup(client)
    _pick(client, headers["writer"], slug, first["id"])
    path = {
        "existing": _path(slug, first["id"]),
        "missing-comment": _path(slug, "abc"),
        "missing-article": _path("no-such-article", first["id"]),
    }[target]

    response = client.request(method, path, headers=auth)

    assert response.status_code == 401
    assert response.json() == {"errors": {"token": [message]}}
    assert _picked(client, slug) == [first["id"]]


@METHODS
@pytest.mark.parametrize("state", ["missing", "draft", "deleted"])
def test_pick_on_unpublished_article_returns_article_not_found(client, record_property, method, state):
    record_property("wi", "add-featured-comment#1.2")
    writer = _register(client, "writer")
    slug, comment_id = "no-such-article", "abc"
    if state == "draft":
        slug = _article(client, writer, draft=True)
    elif state == "deleted":
        slug = _article(client, writer)
        comment_id = _comment(client, writer, slug)["id"]
        assert client.delete(f"/api/articles/{slug}", headers=writer).status_code == 204

    response = client.request(method, _path(slug, comment_id), headers=writer)

    assert response.status_code == 404
    assert response.json() == ARTICLE_NOT_FOUND


# Yorum kontrolü yazarlık kontrolünden öncedir: yazar olmayan da 404 alır.
@METHODS
@pytest.mark.parametrize("requester", ["writer", "ali"])
@pytest.mark.parametrize(
    "comment_id",
    [None, "abc", "0", "-1", "2147483648", "9" * 5000],
    ids=["missing", "letters", "zero", "negative", "above-int", "very-long"],
)
def test_pick_of_missing_comment_returns_not_found(client, record_property, method, requester, comment_id):
    record_property("wi", "add-featured-comment#1.2")
    headers, slug, _, second = _setup(client)
    target = second["id"] + 1000 if comment_id is None else comment_id

    response = client.request(method, _path(slug, target), headers=headers[requester])

    assert response.status_code == 404
    assert response.json() == COMMENT_NOT_FOUND


@METHODS
@pytest.mark.parametrize("requester", ["writer", "ali"])
def test_pick_through_another_article_returns_not_found(client, record_property, method, requester):
    record_property("wi", "add-featured-comment#1.2")
    headers, slug, first, _ = _setup(client)
    other_slug = _article(client, headers["writer"])
    _pick(client, headers["writer"], slug, first["id"])

    response = client.request(method, _path(other_slug, first["id"]), headers=headers[requester])

    assert response.status_code == 404
    assert response.json() == COMMENT_NOT_FOUND
    assert _picked(client, slug) == [first["id"]]


# Yazarlık kontrolü cevap ve gizli kontrolünden öncedir.
@METHODS
@pytest.mark.parametrize("requester", ["ali", "veli"])
@pytest.mark.parametrize("target", ["comment", "reply", "hidden"])
def test_pick_by_non_author_is_forbidden_and_changes_nothing(client, record_property, method, requester, target):
    record_property("wi", "add-featured-comment#1.2")
    headers, slug, first, second = _setup(client)
    comment_id = first["id"]
    if target == "reply":
        comment_id = _reply(client, headers["veli"], slug, first["id"])["id"]
    elif target == "hidden":
        _hide(client, headers["writer"], slug, first["id"])
    _pick(client, headers["writer"], slug, second["id"])

    response = client.request(method, _path(slug, comment_id), headers=headers[requester])

    assert response.status_code == 403
    assert response.json() == FORBIDDEN
    assert _picked(client, slug, headers["writer"]) == [second["id"]]


@pytest.mark.parametrize(("target", "error"), [("reply", IS_REPLY), ("hidden", IS_HIDDEN)], ids=["reply", "hidden"])
def test_reply_and_hidden_comment_cannot_be_picked(client, record_property, target, error):
    record_property("wi", "add-featured-comment#1.2")
    headers, slug, first, second = _setup(client)
    writer = headers["writer"]
    if target == "reply":
        comment_id = _reply(client, headers["veli"], slug, first["id"])["id"]
    else:
        comment_id = second["id"]
        _hide(client, writer, slug, comment_id)
    _pick(client, writer, slug, first["id"])

    response = client.post(_path(slug, comment_id), headers=writer)

    assert response.status_code == 422
    assert response.json() == error
    assert _picked(client, slug, writer) == [first["id"]]


@pytest.mark.parametrize("target", ["reply", "hidden"])
def test_unpick_of_reply_or_hidden_comment_succeeds(client, record_property, target):
    record_property("wi", "add-featured-comment#1.2")
    headers, slug, first, second = _setup(client)
    writer = headers["writer"]
    if target == "reply":
        comment_id = _reply(client, headers["veli"], slug, first["id"])["id"]
    else:
        comment_id = second["id"]
        _hide(client, writer, slug, comment_id)
    _pick(client, writer, slug, first["id"])

    assert _unpick(client, writer, slug, comment_id)["picked"] is False
    assert _picked(client, slug, writer) == [first["id"]]


# 1.3: `picked` alanı


def test_new_comment_and_reply_are_not_picked(client, record_property):
    record_property("wi", "add-featured-comment#1.3")
    headers, slug, first, _ = _setup(client)
    response = client.post(
        f"/api/articles/{slug}/comments", headers=headers["ali"], json={"comment": {"body": "x", "picked": True}}
    )
    reply = _reply(client, headers["veli"], slug, first["id"])

    assert first["picked"] is False
    assert response.status_code == 201
    assert response.json()["comment"]["picked"] is False
    assert reply["picked"] is False
    assert [comment["picked"] for comment in _list(client, slug)] == [False] * 4


def test_other_comment_responses_carry_picked(client, record_property):
    record_property("wi", "add-featured-comment#1.3")
    headers, slug, first, second = _setup(client)
    _pick(client, headers["writer"], slug, first["id"])

    for comment, expected in ((first, True), (second, False)):
        path = f"/api/articles/{slug}/comments/{comment['id']}/like"
        for method in ("POST", "DELETE"):
            response = client.request(method, path, headers=headers["writer"])
            assert response.status_code == 200
            assert response.json()["comment"]["picked"] is expected


@pytest.mark.parametrize("body", ["ilk", "değişti"], ids=["same-text", "new-text"])
def test_editing_keeps_the_pick(client, record_property, body):
    record_property("wi", "add-featured-comment#1.3")
    headers, slug, first, _ = _setup(client)
    _pick(client, headers["writer"], slug, first["id"])

    response = client.put(
        f"/api/articles/{slug}/comments/{first['id']}", headers=headers["ali"], json={"comment": {"body": body}}
    )

    assert response.status_code == 200
    assert response.json()["comment"]["picked"] is True
    assert _picked(client, slug) == [first["id"]]


# 1.4: gizleme ve silme


def test_hiding_removes_the_pick_and_unhiding_does_not_restore_it(client, record_property):
    record_property("wi", "add-featured-comment#1.4")
    headers, slug, first, _ = _setup(client)
    writer = headers["writer"]
    _pick(client, writer, slug, first["id"])

    hidden = _hide(client, writer, slug, first["id"])
    notifications_after_hide = _pick_notifications(client, headers["ali"])
    shown = _hide(client, writer, slug, first["id"], "DELETE")

    assert hidden["picked"] is False
    assert notifications_after_hide == []
    assert shown["picked"] is False
    assert _picked(client, slug) == []


def test_hiding_another_comment_keeps_the_pick(client, record_property):
    record_property("wi", "add-featured-comment#1.4")
    headers, slug, first, second = _setup(client)
    _pick(client, headers["writer"], slug, first["id"])

    _hide(client, headers["writer"], slug, second["id"])

    assert _picked(client, slug) == [first["id"]]
    assert len(_pick_notifications(client, headers["ali"])) == 1


@pytest.mark.parametrize("requester", ["ali", "writer"], ids=["by-owner", "by-article-author"])
def test_deleting_picked_comment_removes_pick_and_notification(client, record_property, requester):
    record_property("wi", "add-featured-comment#1.4")
    headers, slug, first, second = _setup(client)
    _reply(client, headers["veli"], slug, first["id"])
    _pick(client, headers["writer"], slug, first["id"])
    assert len(_pick_notifications(client, headers["ali"])) == 1

    response = client.delete(f"/api/articles/{slug}/comments/{first['id']}", headers=headers[requester])

    assert response.status_code == 204
    assert _picked(client, slug) == []
    assert _pick_notifications(client, headers["ali"]) == []
    # Seçim boşalmıştır: başka yorum seçilebilir.
    _pick(client, headers["writer"], slug, second["id"])
    assert _picked(client, slug) == [second["id"]]


def test_deleting_account_of_picked_comment_owner_removes_the_pick(client, record_property):
    record_property("wi", "add-featured-comment#1.4")
    headers, slug, first, _ = _setup(client)
    _pick(client, headers["writer"], slug, first["id"])

    response = client.request("DELETE", "/api/user", headers=headers["ali"], json={"user": {"password": PASSWORD}})

    assert response.status_code == 204
    assert _picked(client, slug) == []


# 1.5: bildirim


def test_picking_notifies_comment_owner_once(client, record_property):
    record_property("wi", "add-featured-comment#1.5")
    headers, slug, first, _ = _setup(client)

    _pick(client, headers["writer"], slug, first["id"])
    _pick(client, headers["writer"], slug, first["id"])

    body = _notifications(client, headers["ali"])
    assert body["notificationsCount"] == 1
    assert body["unreadCount"] == 1
    (item,) = body["notifications"]
    assert item["type"] == "pick"
    assert item["actor"]["username"] == "writer"
    assert item["article"] == {"slug": slug, "title": TITLE}
    assert item["read"] is False
    assert _pick_notifications(client, headers["veli"]) == []


def test_picking_picked_comment_again_keeps_the_read_notification(client, record_property):
    record_property("wi", "add-featured-comment#1.5")
    headers, slug, first, _ = _setup(client)
    _pick(client, headers["writer"], slug, first["id"])
    assert client.post("/api/notifications/read", headers=headers["ali"]).status_code == 200
    before = _pick_notifications(client, headers["ali"])

    _pick(client, headers["writer"], slug, first["id"])

    assert [item["read"] for item in before] == [True]
    assert _pick_notifications(client, headers["ali"]) == before


def test_changing_and_removing_the_pick_deletes_the_old_notification(client, record_property):
    record_property("wi", "add-featured-comment#1.5")
    headers, slug, first, second = _setup(client)
    writer = headers["writer"]
    _pick(client, writer, slug, first["id"])

    _pick(client, writer, slug, second["id"])

    assert _pick_notifications(client, headers["ali"]) == []
    assert len(_pick_notifications(client, headers["veli"])) == 1

    # Seçili olmayan yorumda `DELETE` seçimi de bildirimi de bozmaz.
    _unpick(client, writer, slug, first["id"])
    assert len(_pick_notifications(client, headers["veli"])) == 1

    _unpick(client, writer, slug, second["id"])
    assert _pick_notifications(client, headers["veli"]) == []


def test_changing_the_pick_keeps_other_notifications_and_other_articles(client, record_property):
    record_property("wi", "add-featured-comment#1.5")
    headers, slug, first, second = _setup(client)
    writer = headers["writer"]
    other_slug = _article(client, writer)
    other = _comment(client, headers["ali"], other_slug)
    _reply(client, headers["veli"], slug, first["id"])
    _pick(client, writer, other_slug, other["id"])
    _pick(client, writer, slug, first["id"])

    _pick(client, writer, slug, second["id"])

    types = sorted(item["type"] for item in _notifications(client, headers["ali"])["notifications"])
    assert types == ["pick", "reply"]
    assert [item["article"]["slug"] for item in _pick_notifications(client, headers["ali"])] == [other_slug]


def test_picking_own_comment_creates_no_notification(client, record_property):
    record_property("wi", "add-featured-comment#1.5")
    writer = _register(client, "writer")
    slug = _article(client, writer)
    comment = _comment(client, writer, slug)

    _pick(client, writer, slug, comment["id"])

    assert _pick_notifications(client, writer) == []


def test_owner_who_blocked_the_author_is_not_notified(client, record_property):
    record_property("wi", "add-featured-comment#1.5")
    headers, slug, first, second = _setup(client)
    _pick(client, headers["writer"], slug, first["id"])
    assert client.post("/api/profiles/writer/block", headers=headers["veli"]).status_code == 200

    picked = _pick(client, headers["writer"], slug, second["id"])

    assert picked["picked"] is True
    assert _pick_notifications(client, headers["veli"]) == []
    assert _pick_notifications(client, headers["ali"]) == []
