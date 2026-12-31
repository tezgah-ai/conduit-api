"""Yazar sessize alma: `POST`/`DELETE /api/profiles/{username}/mute`, `GET /api/user/muted-authors` ve `muted` alanı."""
import secrets

import pytest
from sqlalchemy import func, select

PROFILE_NOT_FOUND = {"errors": {"profile": ["not found"]}}


def _register(client, username):
    """Kullanıcıyı kaydeder ve `Authorization` header'ını döner."""
    # E-posta username'den üretilmez: username `/` içerebilir.
    user = {"username": username, "email": f"m{secrets.token_hex(8)}@jake.jake", "password": "jakejake"}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _profile(response):
    assert response.status_code == 200, response.text
    return response.json()["profile"]


def _mute(client, username, headers):
    return _profile(client.post(f"/api/profiles/{username}/mute", headers=headers))


def _unmute(client, username, headers):
    return _profile(client.delete(f"/api/profiles/{username}/mute", headers=headers))


def _read(client, username, headers=None):
    return _profile(client.get(f"/api/profiles/{username}", headers=headers or {}))


def _muted(client, headers):
    response = client.get("/api/user/muted-authors", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize("username", ["veli", "a/b"], ids=["plain", "slash"])
def test_mute_and_unmute_are_repeatable_and_return_profile(client, record_property, username):
    record_property("wi", "add-author-muting#1.2")
    ali = _register(client, "ali")
    _register(client, username)
    before = _read(client, username, ali)

    for _ in range(2):
        assert _mute(client, username, ali) == {**before, "muted": True}
    assert _muted(client, ali) == {"authors": [username]}
    for _ in range(2):
        assert _unmute(client, username, ali) == {**before, "muted": False}
    assert _muted(client, ali) == {"authors": []}


def test_muting_self_is_not_recorded(client, session, record_property):
    record_property("wi", "add-author-muting#1.2")
    from conduit.models.author_mute import AuthorMute

    ali = _register(client, "ali")

    assert _mute(client, "ali", ali)["muted"] is False
    assert _muted(client, ali) == {"authors": []}
    assert session.scalar(select(func.count()).select_from(AuthorMute)) == 0


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("POST", "/api/profiles/nobody/mute"),
        ("DELETE", "/api/profiles/nobody/mute"),
        ("GET", "/api/user/muted-authors"),
    ],
    ids=["mute", "unmute", "list"],
)
@pytest.mark.parametrize(
    ("headers", "message"),
    [({}, "is missing"), ({"Authorization": "Token abc.def.ghi"}, "is invalid")],
    ids=["no-token", "bad-token"],
)
def test_token_is_required_before_user_check(client, record_property, method, path, headers, message):
    record_property("wi", "add-author-muting#1.2")

    response = client.request(method, path, headers=headers)

    assert response.status_code == 401
    assert response.json() == {"errors": {"token": [message]}}


@pytest.mark.parametrize("method", ["POST", "DELETE"])
def test_missing_user_returns_not_found(client, record_property, method):
    record_property("wi", "add-author-muting#1.2")
    ali = _register(client, "ali")

    response = client.request(method, "/api/profiles/nobody-here/mute", headers=ali)

    assert response.status_code == 404
    assert response.json() == PROFILE_NOT_FOUND


def test_muting_keeps_follows_and_sends_no_notification(client, record_property):
    record_property("wi", "add-author-muting#1.2")
    ali, veli = _register(client, "ali"), _register(client, "veli")
    assert client.post("/api/profiles/veli/follow", headers=ali).status_code == 200
    assert client.post("/api/profiles/ali/follow", headers=veli).status_code == 200
    before = client.get("/api/notifications", headers=veli).json()

    _mute(client, "veli", ali)

    assert _read(client, "veli", ali)["following"] is True
    assert _read(client, "ali", veli)["following"] is True
    assert client.get("/api/notifications", headers=veli).json() == before

    _unmute(client, "veli", ali)

    assert _read(client, "veli", ali)["following"] is True
    assert client.get("/api/notifications", headers=veli).json() == before


def test_muted_authors_are_sorted_and_belong_to_the_user(client, record_property):
    record_property("wi", "add-author-muting#1.3")
    ali, veli = _register(client, "ali"), _register(client, "veli")
    for name in ("zeki", "ayse", "mert"):
        _register(client, name)
        _mute(client, name, ali)
    _mute(client, "ayse", veli)

    _unmute(client, "ayse", veli)

    assert _muted(client, ali) == {"authors": ["ayse", "mert", "zeki"]}
    assert _muted(client, veli) == {"authors": []}


def test_muted_field_is_true_only_for_the_user_who_muted(client, record_property):
    record_property("wi", "add-author-muting#1.3")
    ali, veli, ayse = (_register(client, name) for name in ("ali", "veli", "ayse"))
    _mute(client, "veli", ali)

    assert _read(client, "veli", ali)["muted"] is True
    assert _read(client, "veli", ayse)["muted"] is False
    assert _read(client, "veli", veli)["muted"] is False
    assert _read(client, "veli")["muted"] is False
    assert _read(client, "veli", {"Authorization": "Token abc.def.ghi"})["muted"] is False
    assert _read(client, "ali", veli)["muted"] is False


def test_other_profile_actions_report_muted(client, record_property):
    record_property("wi", "add-author-muting#1.3")
    ali = _register(client, "ali")
    _register(client, "veli")
    _mute(client, "veli", ali)

    for action in ("follow", "block"):
        path = f"/api/profiles/veli/{action}"
        assert _profile(client.post(path, headers=ali))["muted"] is True
        assert _profile(client.delete(path, headers=ali))["muted"] is True
