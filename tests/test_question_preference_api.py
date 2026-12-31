"""`acceptsQuestions` alanı: User ve Profile cevapları ile `PUT /api/user` doğrulaması."""
import pytest

PASSWORD = "jakejake"


def _register(client, username="ali"):
    user = {"username": username, "email": f"{username}@jake.jake", "password": PASSWORD}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _put(client, headers, **fields):
    return client.put("/api/user", headers=headers, json={"user": fields})


def _current(client, headers):
    return client.get("/api/user", headers=headers).json()["user"]


def _profile(client, username="ali", headers=None):
    response = client.get(f"/api/profiles/{username}", headers=headers or {})
    assert response.status_code == 200
    return response.json()["profile"]


def test_new_account_accepts_questions_in_every_user_and_profile_response(client, record_property):
    record_property("wi", "add-author-questions#1.2")
    headers = _register(client)
    other = _register(client, "veli")
    credentials = {"email": "ali@jake.jake", "password": PASSWORD}

    assert _current(client, headers)["acceptsQuestions"] is True
    assert client.post("/api/users/login", json={"user": credentials}).json()["user"]["acceptsQuestions"] is True
    assert _profile(client)["acceptsQuestions"] is True
    followed = client.post("/api/profiles/ali/follow", headers=other)
    assert followed.json()["profile"]["acceptsQuestions"] is True


def test_preference_can_be_turned_off_and_on(client, record_property):
    record_property("wi", "add-author-questions#1.2")
    headers = _register(client)

    for value in (False, True):
        response = _put(client, headers, acceptsQuestions=value)

        assert response.status_code == 200
        assert response.json()["user"]["acceptsQuestions"] is value
        assert _current(client, headers)["acceptsQuestions"] is value
        assert _profile(client)["acceptsQuestions"] is value


def test_update_without_the_field_keeps_the_preference(client, record_property):
    record_property("wi", "add-author-questions#1.2")
    headers = _register(client)
    assert _put(client, headers, acceptsQuestions=False).status_code == 200

    response = _put(client, headers, bio="yeni")

    assert response.status_code == 200
    assert response.json()["user"]["acceptsQuestions"] is False


@pytest.mark.parametrize("value", ["false", "", 0, 1, None, [], {}])
def test_non_boolean_preference_is_rejected_and_changes_nothing(client, record_property, value):
    record_property("wi", "add-author-questions#1.2")
    headers = _register(client)

    response = _put(client, headers, acceptsQuestions=value, bio="yeni")

    assert response.status_code == 422
    assert response.json() == {"errors": {"acceptsQuestions": ["is invalid"]}}
    user = _current(client, headers)
    assert user["acceptsQuestions"] is True
    assert user["bio"] is None
