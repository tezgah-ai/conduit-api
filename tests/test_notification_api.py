"""`GET /api/notifications` ve `POST /api/notifications/read`."""
from datetime import datetime

import pytest

PATH = "/api/notifications"
READ_PATH = "/api/notifications/read"
BAD_TOKEN = {"Authorization": "Token abc.def.ghi"}
EMPTY = {"notifications": [], "notificationsCount": 0, "unreadCount": 0}


def _register(client, username):
    """Kullanıcıyı kaydeder ve `Authorization` header'ını döner."""
    user = {"username": username, "email": f"{username}@jake.jake", "password": "jakejake"}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _follow(client, headers, username):
    assert client.post(f"/api/profiles/{username}/follow", headers=headers).status_code == 200


def _get(client, headers, query=""):
    response = client.get(f"{PATH}{query}", headers=headers)
    assert response.status_code == 200
    return response.json()


def _followed_by(client, *names):
    """`writer`ı sırayla `names` kullanıcıları takip eder; `writer`ın header'ını döner."""
    writer = _register(client, "writer")
    for name in names:
        _follow(client, _register(client, name), "writer")
    return writer


def _actors(body):
    return [item["actor"]["username"] for item in body["notifications"]]


def test_new_user_has_no_notifications(client, record_property):
    record_property("wi", "add-notifications#1.4")

    assert _get(client, _register(client, "writer")) == EMPTY


def test_follow_notification_fields(client, record_property):
    record_property("wi", "add-notifications#1.4")
    writer = _register(client, "writer")
    ali = _register(client, "ali")
    image = "https://example.com/ali.png"
    assert client.put("/api/user", headers=ali, json={"user": {"image": image}}).status_code == 200
    _follow(client, ali, "writer")

    body = _get(client, writer)

    assert body["notificationsCount"] == 1
    assert body["unreadCount"] == 1
    (item,) = body["notifications"]
    assert isinstance(item["id"], int)
    assert item["type"] == "follow"
    assert item["actor"]["username"] == "ali"
    assert item["actor"]["image"] == image
    assert item["article"] is None
    assert datetime.fromisoformat(item["createdAt"]).tzinfo is not None
    assert item["read"] is False


@pytest.mark.parametrize("kind", ["comment", "favorite"])
def test_article_notification_carries_slug_and_title(client, record_property, kind):
    record_property("wi", "add-notifications#1.4")
    writer = _register(client, "writer")
    ali = _register(client, "ali")
    article = {"title": "Dragons", "description": "d", "body": "b"}
    slug = client.post("/api/articles", headers=writer, json={"article": article}).json()["article"]["slug"]
    if kind == "comment":
        response = client.post(f"/api/articles/{slug}/comments", headers=ali, json={"comment": {"body": "x"}})
        assert response.status_code == 201
    else:
        assert client.post(f"/api/articles/{slug}/favorite", headers=ali).status_code == 200

    (item,) = _get(client, writer)["notifications"]

    assert item["type"] == kind
    assert item["actor"]["username"] == "ali"
    assert item["article"] == {"slug": slug, "title": "Dragons"}


def test_list_is_newest_first_own_only_and_reading_does_not_mark(client, record_property):
    record_property("wi", "add-notifications#1.4")
    writer = _followed_by(client, "ali", "ayse")
    other = _register(client, "other")

    first = _get(client, writer)
    second = _get(client, writer)

    assert _actors(first) == _actors(second) == ["ayse", "ali"]
    assert second["unreadCount"] == 2
    assert _get(client, other) == EMPTY


@pytest.mark.parametrize(
    ("query", "actors"),
    [("?limit=1&offset=1", ["b"]), ("?limit=2", ["c", "b"]), ("?offset=2", ["a"]), ("?limit=0", []), ("?offset=5", [])],
)
def test_pagination_applies_only_to_the_list(client, record_property, query, actors):
    record_property("wi", "add-notifications#1.4")
    writer = _followed_by(client, "a", "b", "c")

    body = _get(client, writer, query)

    assert _actors(body) == actors
    assert body["notificationsCount"] == 3
    assert body["unreadCount"] == 3


def test_default_limit_is_twenty_and_read_marks_all(client, record_property):
    record_property("wi", "add-notifications#1.4")
    names = [f"user{number}" for number in range(21)]
    writer = _followed_by(client, *names)

    page = _get(client, writer)
    response = client.post(READ_PATH, headers=writer)
    after = _get(client, writer, "?limit=21")

    assert _actors(page) == names[:0:-1]
    assert page["notificationsCount"] == 21
    assert page["unreadCount"] == 21
    assert response.status_code == 200
    assert response.json() == {"unreadCount": 0}
    assert [item["read"] for item in after["notifications"]] == [True] * 21
    assert after["notificationsCount"] == 21
    assert after["unreadCount"] == 0


def test_notification_after_read_is_unread(client, record_property):
    record_property("wi", "add-notifications#1.4")
    writer = _followed_by(client, "ali")
    assert client.post(READ_PATH, headers=writer).status_code == 200
    _follow(client, _register(client, "ayse"), "writer")

    body = _get(client, writer)

    assert body["unreadCount"] == 1
    assert [item["read"] for item in body["notifications"]] == [False, True]


def test_read_does_not_change_other_users_notifications(client, record_property):
    record_property("wi", "add-notifications#1.4")
    writer = _followed_by(client, "ali")
    other = _register(client, "other")
    _follow(client, writer, "other")

    assert client.post(READ_PATH, headers=writer).status_code == 200

    body = _get(client, other)
    assert body["unreadCount"] == 1
    assert [item["read"] for item in body["notifications"]] == [False]


@pytest.mark.parametrize(
    ("query", "fields"),
    [("?limit=-1&offset=abc", ["limit", "offset"]), ("?limit=1.5", ["limit"]), ("?offset=-1", ["offset"])],
)
def test_invalid_pagination_is_rejected(client, record_property, query, fields):
    record_property("wi", "add-notifications#1.4")
    headers = _register(client, "writer")

    response = client.get(f"{PATH}{query}", headers=headers)

    assert response.status_code == 422
    assert response.json() == {"errors": {field: ["is invalid"] for field in fields}}


@pytest.mark.parametrize(
    ("method", "path"), [("GET", f"{PATH}?limit=abc"), ("POST", READ_PATH)], ids=["list", "read"]
)
@pytest.mark.parametrize(
    ("headers", "message"), [({}, "is missing"), (BAD_TOKEN, "is invalid")], ids=["no-header", "bad-token"]
)
def test_identity_is_required(client, record_property, method, path, headers, message):
    record_property("wi", "add-notifications#1.4")
    writer = _followed_by(client, "ali")

    response = client.request(method, path, headers=headers)

    assert response.status_code == 401
    assert response.json() == {"errors": {"token": [message]}}
    assert _get(client, writer)["unreadCount"] == 1
