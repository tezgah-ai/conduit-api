"""Profil cevabındaki `commonFollowers`: token sahibinin takip ettiklerinden profildeki kullanıcıyı takip edenler."""
import pytest
from sqlalchemy import event, insert, select

from conduit.models.block import Block
from conduit.models.user import User

NOBODY = {"count": 0, "usernames": []}


def _register(client, username):
    """Kullanıcıyı kaydeder ve `Authorization` header'ını döner."""
    user = {"username": username, "email": f"{username.lower()}@jake.jake", "password": "jakejake"}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _users(client, *names):
    return {name: _register(client, name) for name in names}


def _follow(client, headers, *usernames):
    for username in usernames:
        assert client.post(f"/api/profiles/{username}/follow", headers=headers).status_code == 200


def _common(response):
    assert response.status_code == 200
    return response.json()["profile"]["commonFollowers"]


def _read(client, username, headers=None):
    return _common(client.get(f"/api/profiles/{username}", headers=headers or {}))


def _scene(client, *common):
    """`ali` verilen kişileri takip eder, onların her biri de `hedef` kullanıcısını takip eder."""
    users = _users(client, "ali", "hedef", *common)
    for name in common:
        _follow(client, users["ali"], name)
        _follow(client, users[name], "hedef")
    return users


def test_counts_only_followees_of_viewer_who_follow_the_profile(client, record_property):
    record_property("wi", "add-common-followers#1.1")
    users = _scene(client, "veli", "can")
    users |= _users(client, "oya", "ece", "nur", "efe")
    ali = users["ali"]
    # `oya`yı `ali` takip etmez.
    _follow(client, users["oya"], "hedef")
    # `ece` `hedef` kullanıcısını takip etmez.
    _follow(client, ali, "ece")
    # Ters yönler sayılmaz: `nur` `ali`yi takip eder ama `ali` onu takip etmez; `efe`yi `hedef` takip eder.
    _follow(client, users["nur"], "ali", "hedef")
    _follow(client, ali, "efe")
    _follow(client, users["hedef"], "efe")

    assert _read(client, "hedef", ali) == {"count": 2, "usernames": ["can", "veli"]}


def test_returns_total_count_and_first_three_names_ignoring_case(client, record_property):
    record_property("wi", "add-common-followers#1.1")
    users = _scene(client, "deniz", "cem", "ayla", "Bora")

    assert _read(client, "hedef", users["ali"]) == {"count": 4, "usernames": ["ayla", "Bora", "cem"]}


def test_query_count_does_not_grow_with_common_followers(client, connection, record_property):
    record_property("wi", "add-common-followers#1.1")
    users = _scene(client, "veli")
    ali = users["ali"]
    statements = []

    def count(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    def read():
        statements.clear()
        event.listen(connection, "before_cursor_execute", count)
        try:
            found = _read(client, "hedef", ali)
        finally:
            event.remove(connection, "before_cursor_execute", count)
        return found, len(statements)

    one, queries_for_one = read()
    for name in ("can", "ece", "nur", "oya"):
        _follow(client, _register(client, name), "hedef")
        _follow(client, ali, name)
    five, queries_for_five = read()

    assert one == {"count": 1, "usernames": ["veli"]}
    assert five == {"count": 5, "usernames": ["can", "ece", "nur"]}
    assert queries_for_five == queries_for_one


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Token abc.def.ghi"}], ids=["anonymous", "bad-token"])
def test_is_empty_without_valid_token(client, record_property, headers):
    record_property("wi", "add-common-followers#1.2")
    _scene(client, "veli")

    assert _read(client, "hedef", headers) == NOBODY


def test_is_empty_on_own_profile(client, record_property):
    record_property("wi", "add-common-followers#1.2")
    users = _users(client, "ali", "veli")
    _follow(client, users["ali"], "veli")
    _follow(client, users["veli"], "ali")

    assert _read(client, "ali", users["ali"]) == NOBODY


# Engelleme endpoint'i takipleri siler; sorgunun engeli ayrıca elediğini görmek için kayıt doğrudan eklenir.
@pytest.mark.parametrize(
    ("blocker", "blocked", "expected"),
    [
        ("ali", "can", {"count": 1, "usernames": ["veli"]}),
        ("can", "ali", {"count": 1, "usernames": ["veli"]}),
        ("hedef", "can", {"count": 1, "usernames": ["veli"]}),
        ("can", "hedef", {"count": 1, "usernames": ["veli"]}),
        ("ali", "hedef", NOBODY),
        ("hedef", "ali", NOBODY),
    ],
    ids=[
        "viewer-blocks-follower",
        "follower-blocks-viewer",
        "profile-blocks-follower",
        "follower-blocks-profile",
        "viewer-blocks-profile",
        "profile-blocks-viewer",
    ],
)
def test_block_excludes_even_when_follow_records_remain(
    client, connection, record_property, blocker, blocked, expected
):
    record_property("wi", "add-common-followers#1.4")
    users = _scene(client, "can", "veli")
    ids = dict(connection.execute(select(User.username, User.id)).all())
    connection.execute(insert(Block).values(blocker_id=ids[blocker], blocked_id=ids[blocked]))

    assert _read(client, "hedef", users["ali"]) == expected


def test_block_between_other_users_does_not_exclude(client, record_property):
    record_property("wi", "add-common-followers#1.2")
    users = _scene(client, "can", "veli")
    users |= _users(client, "oya")
    for name in ("can", "hedef", "ali"):
        assert client.post(f"/api/profiles/{name}/block", headers=users["oya"]).status_code == 200

    # `oya`nın engelleri `oya` ile ilgili kişiler arasındadır; `ali`nin gördüğünü değiştirmez.
    assert _read(client, "hedef", users["ali"]) == {"count": 2, "usernames": ["can", "veli"]}


def test_every_profile_response_has_common_followers(client, record_property):
    record_property("wi", "add-common-followers#1.3")
    users = _scene(client, "veli")
    ali = users["ali"]
    path = "/api/profiles/hedef"
    found = {"count": 1, "usernames": ["veli"]}

    assert _common(client.get(path, headers=ali)) == found
    assert _common(client.post(f"{path}/follow", headers=ali)) == found
    assert _common(client.delete(f"{path}/follow", headers=ali)) == found
    assert _common(client.post(f"{path}/block", headers=ali)) == NOBODY
    assert _common(client.delete(f"{path}/block", headers=ali)) == found


def test_author_objects_have_no_common_followers(client, record_property):
    record_property("wi", "add-common-followers#1.3")
    users = _scene(client, "veli")
    ali = users["ali"]
    article = {"title": "Common followers", "description": "d", "body": "b"}
    created = client.post("/api/articles", headers=users["hedef"], json={"article": article})
    assert created.status_code == 201
    slug = created.json()["article"]["slug"]

    read = client.get(f"/api/articles/{slug}", headers=ali)

    assert _read(client, "hedef", ali) == {"count": 1, "usernames": ["veli"]}
    assert "commonFollowers" not in read.json()["article"]["author"]
