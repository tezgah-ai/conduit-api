"""`/api/profiles/{username}` ve `/api/profiles/{username}/follow` endpoint'leri."""
import pytest

PROFILE_NOT_FOUND = {"errors": {"profile": ["not found"]}}


def _register(client, username="jake"):
    """Kullanıcıyı kaydeder ve `Authorization` header'ını döner."""
    user = {"username": username, "email": f"{username}@jake.jake", "password": "jakejake"}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _profile(response):
    assert response.status_code == 200
    return response.json()["profile"]


def _expected(username, following, bio=None, image=None):
    return {"username": username, "bio": bio, "image": image, "following": following}


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Token abc.def.ghi"}], ids=["anonymous", "bad-token"])
def test_get_profile_without_session(client, record_property, headers):
    record_property("wi", "add-profiles#1.3")
    author = _register(client, "anna")
    fields = {"bio": "I work at statefarm", "image": "https://example.com/anna.png"}
    assert client.put("/api/user", headers=author, json={"user": fields}).status_code == 200

    response = client.get("/api/profiles/anna", headers=headers)

    assert _profile(response) == _expected("anna", False, **fields)


def test_get_missing_profile_returns_not_found(client, record_property):
    record_property("wi", "add-profiles#1.3")

    response = client.get("/api/profiles/nobody-here")

    assert response.status_code == 404
    assert response.json() == PROFILE_NOT_FOUND


def test_follow_and_unfollow_are_repeatable_and_per_user(client, record_property):
    record_property("wi", "add-profiles#1.3")
    _register(client, "anna")
    jake = _register(client)
    other = _register(client, "other")
    path = "/api/profiles/anna"

    for _ in range(2):
        assert _profile(client.post(f"{path}/follow", headers=jake)) == _expected("anna", True)
        assert _profile(client.get(path, headers=jake)) == _expected("anna", True)
    assert _profile(client.get(path, headers=other)) == _expected("anna", False)
    assert _profile(client.get(path)) == _expected("anna", False)

    for _ in range(2):
        assert _profile(client.delete(f"{path}/follow", headers=jake)) == _expected("anna", False)
        assert _profile(client.get(path, headers=jake)) == _expected("anna", False)


def test_follow_self_is_ignored(client, record_property):
    record_property("wi", "add-profiles#1.3")
    jake = _register(client)

    assert _profile(client.post("/api/profiles/jake/follow", headers=jake)) == _expected("jake", False)
    assert _profile(client.get("/api/profiles/jake", headers=jake)) == _expected("jake", False)
    assert _profile(client.delete("/api/profiles/jake/follow", headers=jake)) == _expected("jake", False)


@pytest.mark.parametrize(
    ("headers", "message"),
    [({}, "is missing"), ({"Authorization": "Token abc.def.ghi"}, "is invalid")],
    ids=["no-header", "bad-token"],
)
@pytest.mark.parametrize("username", ["anna", "nobody-here"], ids=["existing", "missing"])
@pytest.mark.parametrize("method", ["POST", "DELETE"])
def test_follow_requests_check_identity_first(client, record_property, method, username, headers, message):
    record_property("wi", "add-profiles#1.3")
    _register(client, "anna")

    response = client.request(method, f"/api/profiles/{username}/follow", headers=headers)

    assert response.status_code == 401
    assert response.json() == {"errors": {"token": [message]}}


@pytest.mark.parametrize("method", ["POST", "DELETE"])
def test_follow_requests_for_missing_user_return_not_found(client, record_property, method):
    record_property("wi", "add-profiles#1.3")
    jake = _register(client)

    response = client.request(method, "/api/profiles/nobody-here/follow", headers=jake)

    assert response.status_code == 404
    assert response.json() == PROFILE_NOT_FOUND
