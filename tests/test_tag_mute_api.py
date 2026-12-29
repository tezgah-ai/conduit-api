"""Etiket susturma: `POST`/`DELETE /api/tags/{tag}/mute`, `GET /api/tags/muted` ve takiple ilişkisi."""
from urllib.parse import quote

import pytest

TOO_LONG = {"errors": {"tag": ["is too long (maximum is 100 characters)"]}}
INVALID_TAG = {"errors": {"tag": ["is invalid"]}}


def _register(client, username):
    user = {"username": username, "email": f"{username}@jake.jake", "password": "jakejake"}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _url(tag, action="mute"):
    return f"/api/tags/{quote(tag, safe='')}/{action}"


def _call(client, method, tag, headers, action="mute"):
    response = client.request(method, _url(tag, action), headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def _list(client, headers, kind="muted"):
    response = client.get(f"/api/tags/{kind}", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def _state(tag, muted):
    return {"tag": {"name": tag, "muted": muted}}


def test_mute_and_unmute_are_repeatable(client, record_property):
    record_property("wi", "add-tag-muting#1.2")
    ali = _register(client, "ali")

    assert _list(client, ali) == {"tags": []}
    assert _call(client, "POST", "go", ali) == _state("go", True)
    assert _call(client, "POST", "go", ali) == _state("go", True)
    assert _list(client, ali) == {"tags": ["go"]}
    assert _call(client, "DELETE", "go", ali) == _state("go", False)
    assert _call(client, "DELETE", "go", ali) == _state("go", False)
    assert _list(client, ali) == {"tags": []}


def test_muted_tags_are_sorted_and_belong_to_the_user(client, record_property):
    record_property("wi", "add-tag-muting#1.2")
    ali, veli = _register(client, "ali"), _register(client, "veli")
    for tag in ("rust", "go", "python"):
        _call(client, "POST", tag, ali)
    _call(client, "POST", "go", veli)

    _call(client, "DELETE", "go", veli)

    assert _list(client, ali) == {"tags": ["go", "python", "rust"]}
    assert _list(client, veli) == {"tags": []}


@pytest.mark.parametrize(
    "tag",
    ["c#/.net core", "a/b/mute", "a/follow", "muted", "yazılım?%", "ş" * 100],
    ids=["special", "slashes", "follow-suffix", "muted", "query-chars", "100-characters"],
)
def test_any_storable_tag_up_to_100_characters_can_be_muted(client, record_property, tag):
    record_property("wi", "add-tag-muting#1.2")
    ali = _register(client, "ali")

    assert _call(client, "POST", tag, ali) == _state(tag, True)
    assert _list(client, ali) == {"tags": [tag]}
    assert _call(client, "DELETE", tag, ali) == _state(tag, False)
    assert _list(client, ali) == {"tags": []}


@pytest.mark.parametrize("method", ["POST", "DELETE"])
@pytest.mark.parametrize(
    ("tag", "expected"), [("x" * 101, TOO_LONG), ("a\x00b", INVALID_TAG)], ids=["too-long", "nul"]
)
def test_invalid_tag_is_rejected(client, record_property, method, tag, expected):
    record_property("wi", "add-tag-muting#1.2")
    ali = _register(client, "ali")

    response = client.request(method, _url(tag), headers=ali)

    assert response.status_code == 422
    assert response.json() == expected
    assert _list(client, ali) == {"tags": []}


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("POST", "/api/tags/go/mute"),
        ("DELETE", "/api/tags/go/mute"),
        ("GET", "/api/tags/muted"),
        ("POST", f"/api/tags/{'x' * 101}/mute"),
    ],
    ids=["mute", "unmute", "list", "invalid-tag"],
)
@pytest.mark.parametrize(
    ("headers", "message"),
    [({}, "is missing"), ({"Authorization": "Token abc.def.ghi"}, "is invalid")],
    ids=["no-token", "bad-token"],
)
def test_token_is_required(client, record_property, method, path, headers, message):
    record_property("wi", "add-tag-muting#1.2")

    response = client.request(method, path, headers=headers)

    assert response.status_code == 401
    assert response.json() == {"errors": {"token": [message]}}


def test_muting_removes_only_own_follow_of_that_tag(client, record_property):
    record_property("wi", "add-tag-muting#1.3")
    ali, veli = _register(client, "ali"), _register(client, "veli")
    for headers in (ali, veli):
        _call(client, "POST", "go", headers, "follow")
    _call(client, "POST", "Go", ali, "follow")
    _call(client, "POST", "rust", ali, "follow")

    _call(client, "POST", "go", ali)

    assert _list(client, ali, "followed") == {"tags": ["Go", "rust"]}
    assert _list(client, ali) == {"tags": ["go"]}
    assert _list(client, veli, "followed") == {"tags": ["go"]}


def test_following_removes_only_own_mute_of_that_tag(client, record_property):
    record_property("wi", "add-tag-muting#1.3")
    ali, veli = _register(client, "ali"), _register(client, "veli")
    for headers in (ali, veli):
        _call(client, "POST", "go", headers)
    _call(client, "POST", "rust", ali)

    _call(client, "POST", "go", ali, "follow")

    assert _list(client, ali) == {"tags": ["rust"]}
    assert _list(client, ali, "followed") == {"tags": ["go"]}
    assert _list(client, veli) == {"tags": ["go"]}


def test_unmuting_does_not_restore_the_follow(client, record_property):
    record_property("wi", "add-tag-muting#1.3")
    ali = _register(client, "ali")
    _call(client, "POST", "go", ali, "follow")
    _call(client, "POST", "go", ali)

    _call(client, "DELETE", "go", ali)

    assert _list(client, ali, "followed") == {"tags": []}
    assert _list(client, ali) == {"tags": []}


def test_unmuting_and_unfollowing_leave_the_other_record(client, record_property):
    record_property("wi", "add-tag-muting#1.3")
    ali = _register(client, "ali")
    _call(client, "POST", "go", ali, "follow")
    _call(client, "POST", "rust", ali)

    _call(client, "DELETE", "go", ali)
    _call(client, "DELETE", "rust", ali, "follow")

    assert _list(client, ali, "followed") == {"tags": ["go"]}
    assert _list(client, ali) == {"tags": ["rust"]}
