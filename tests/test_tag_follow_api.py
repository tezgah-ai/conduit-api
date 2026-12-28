"""Etiket takibi: `POST`/`DELETE /api/tags/{tag}/follow` ve `GET /api/tags/followed`."""
from urllib.parse import quote

import pytest

TOO_LONG = {"errors": {"tag": ["is too long (maximum is 100 characters)"]}}
INVALID_TAG = {"errors": {"tag": ["is invalid"]}}


def _register(client, username):
    user = {"username": username, "email": f"{username}@jake.jake", "password": "jakejake"}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _url(tag):
    return f"/api/tags/{quote(tag, safe='')}/follow"


def _call(client, method, tag, headers):
    response = client.request(method, _url(tag), headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def _followed(client, headers):
    response = client.get("/api/tags/followed", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def _state(tag, following):
    return {"tag": {"name": tag, "following": following}}


def test_follow_and_unfollow_are_repeatable(client, record_property):
    record_property("wi", "add-tag-following#1.2")
    ali = _register(client, "ali")

    assert _followed(client, ali) == {"tags": []}
    assert _call(client, "POST", "go", ali) == _state("go", True)
    assert _call(client, "POST", "go", ali) == _state("go", True)
    assert _followed(client, ali) == {"tags": ["go"]}
    assert _call(client, "DELETE", "go", ali) == _state("go", False)
    assert _call(client, "DELETE", "go", ali) == _state("go", False)
    assert _followed(client, ali) == {"tags": []}


def test_followed_tags_are_sorted_and_belong_to_the_user(client, record_property):
    record_property("wi", "add-tag-following#1.2")
    ali, veli = _register(client, "ali"), _register(client, "veli")
    for tag in ("rust", "go", "python"):
        _call(client, "POST", tag, ali)
    _call(client, "POST", "go", veli)

    _call(client, "DELETE", "go", veli)

    assert _followed(client, ali) == {"tags": ["go", "python", "rust"]}
    assert _followed(client, veli) == {"tags": []}


@pytest.mark.parametrize(
    "tag",
    ["c#/.net core", "a/b/follow", "followed", "yazılım?%", "ş" * 100],
    ids=["special", "slashes", "followed", "query-chars", "100-characters"],
)
def test_any_storable_tag_up_to_100_characters_can_be_followed(client, record_property, tag):
    record_property("wi", "add-tag-following#1.2")
    ali = _register(client, "ali")

    assert _call(client, "POST", tag, ali) == _state(tag, True)
    assert _followed(client, ali) == {"tags": [tag]}
    assert _call(client, "DELETE", tag, ali) == _state(tag, False)
    assert _followed(client, ali) == {"tags": []}


@pytest.mark.parametrize("method", ["POST", "DELETE"])
@pytest.mark.parametrize(
    ("tag", "expected"), [("x" * 101, TOO_LONG), ("a\x00b", INVALID_TAG)], ids=["too-long", "nul"]
)
def test_invalid_tag_is_rejected(client, record_property, method, tag, expected):
    record_property("wi", "add-tag-following#1.2")
    ali = _register(client, "ali")

    response = client.request(method, _url(tag), headers=ali)

    assert response.status_code == 422
    assert response.json() == expected
    assert _followed(client, ali) == {"tags": []}


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("POST", "/api/tags/go/follow"),
        ("DELETE", "/api/tags/go/follow"),
        ("GET", "/api/tags/followed"),
        ("POST", f"/api/tags/{'x' * 101}/follow"),
    ],
    ids=["follow", "unfollow", "list", "invalid-tag"],
)
@pytest.mark.parametrize(
    ("headers", "message"),
    [({}, "is missing"), ({"Authorization": "Token abc.def.ghi"}, "is invalid")],
    ids=["no-token", "bad-token"],
)
def test_token_is_required(client, record_property, method, path, headers, message):
    record_property("wi", "add-tag-following#1.2")

    response = client.request(method, path, headers=headers)

    assert response.status_code == 401
    assert response.json() == {"errors": {"token": [message]}}
