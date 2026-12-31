import pytest
from sqlalchemy import select

JAKE = {"username": "jake", "email": "jake@jake.jake", "password": "jakejake"}
BLANK = ["can't be blank"]
INVALID = ["is invalid"]
TAKEN = ["has already been taken"]


def _register(client, **overrides):
    return client.post("/api/users", json={"user": {**JAKE, **overrides}})


def _login(client, **user):
    return client.post("/api/users/login", json={"user": user})


def _current_user(client, authorization: str | None = None):
    headers = {} if authorization is None else {"Authorization": authorization}
    return client.get("/api/user", headers=headers)


# 1.4: hata cevapları


@pytest.mark.parametrize(
    ("body", "errors"),
    [
        ({"user": {}}, {"username": BLANK, "email": BLANK, "password": BLANK}),
        ({}, {"username": BLANK, "email": BLANK, "password": BLANK}),
        ({"user": {**JAKE, "username": "", "password": None}}, {"username": BLANK, "password": BLANK}),
        ({"user": {**JAKE, "email": "not-an-email"}}, {"email": INVALID}),
        ({"user": {**JAKE, "username": 5}}, {"username": INVALID}),
    ],
    ids=["empty-user", "no-user", "blank-and-null", "bad-email", "non-string"],
)
def test_register_validation_errors(client, record_property, body, errors):
    record_property("wi", "add-auth#1.4")
    response = client.post("/api/users", json=body)
    assert response.status_code == 422
    assert response.json() == {"errors": errors}


@pytest.mark.parametrize(
    ("body", "errors"),
    [
        ({"user": {}}, {"email": BLANK, "password": BLANK}),
        ({}, {"email": BLANK, "password": BLANK}),
        ({"user": {"email": "not-an-email", "password": "jakejake"}}, {"email": INVALID}),
        ({"user": {"email": "jake@jake.jake", "password": 5}}, {"password": INVALID}),
    ],
    ids=["empty-user", "no-user", "bad-email", "non-string"],
)
def test_login_validation_errors(client, record_property, body, errors):
    record_property("wi", "add-auth#1.4")
    response = client.post("/api/users/login", json=body)
    assert response.status_code == 422
    assert response.json() == {"errors": errors}


def test_validation_runs_before_uniqueness_check(client, record_property):
    record_property("wi", "add-auth#1.4")
    assert _register(client).status_code == 201

    response = _register(client, email="not-an-email")

    assert response.status_code == 422
    assert response.json() == {"errors": {"email": INVALID}}


@pytest.mark.parametrize(
    ("overrides", "errors"),
    [
        ({"email": "other@jake.jake"}, {"username": TAKEN}),
        ({"username": "other"}, {"email": TAKEN}),
        ({}, {"username": TAKEN, "email": TAKEN}),
    ],
    ids=["username", "email", "both"],
)
def test_register_conflicts(client, record_property, overrides, errors):
    record_property("wi", "add-auth#1.4")
    assert _register(client).status_code == 201

    response = _register(client, **overrides)

    assert response.status_code == 409
    assert response.json() == {"errors": errors}


@pytest.mark.parametrize(
    "credentials",
    [
        {"email": "jake@jake.jake", "password": "wrong-password"},
        {"email": "nobody@jake.jake", "password": "jakejake"},
    ],
    ids=["wrong-password", "unknown-email"],
)
def test_login_with_bad_credentials(client, record_property, credentials):
    record_property("wi", "add-auth#1.4")
    assert _register(client).status_code == 201

    response = _login(client, **credentials)

    assert response.status_code == 401
    assert response.json() == {"errors": {"credentials": ["invalid"]}}


@pytest.mark.parametrize(
    ("authorization", "message"),
    [
        (None, "is missing"),
        ("Token abc.def.ghi", "is invalid"),
    ],
    ids=["no-header", "bad-token"],
)
def test_current_user_requires_valid_token(client, record_property, authorization, message):
    record_property("wi", "add-auth#1.4")
    response = _current_user(client, authorization)
    assert response.status_code == 401
    assert response.json() == {"errors": {"token": [message]}}
    # Mevcut davranış korunur: bilinmeyen adres aynı cevabı vermeye devam eder.
    unknown = client.get("/api/does-not-exist")
    assert unknown.status_code == 404
    assert unknown.json() == {"detail": "Not Found"}


def test_current_user_rejects_bearer_scheme(client, record_property):
    record_property("wi", "add-auth#1.4")
    token = _register(client).json()["user"]["token"]

    response = _current_user(client, f"Bearer {token}")

    assert response.status_code == 401
    assert response.json() == {"errors": {"token": ["is missing"]}}


# 1.5: endpoint'ler


def test_register_returns_user_without_password(client, record_property):
    record_property("wi", "add-auth#1.5")
    response = _register(client)

    assert response.status_code == 201
    assert response.headers["content-type"].startswith("application/json")
    user = response.json()["user"]
    token = user.pop("token")
    assert user == {
        "username": "jake",
        "email": "jake@jake.jake",
        "bio": None,
        "image": None,
        "hideCovers": False,
        "acceptsQuestions": True,
        "links": [],
        "notificationPreferences": dict.fromkeys(
            ("follow", "comment", "reply", "mention", "favorite", "article", "announcement", "recommendation", "goal"),
            True,
        ),
    }
    assert len(token.split(".")) == 3


def test_register_keeps_values_as_sent(client, record_property):
    record_property("wi", "add-auth#1.5")
    response = _register(client, username="JaKe", email="Jake.Doe@Jake.JAKE")

    assert response.status_code == 201
    assert response.json()["user"]["username"] == "JaKe"
    assert response.json()["user"]["email"] == "Jake.Doe@Jake.JAKE"


def test_login_returns_user_with_working_token(client, record_property):
    record_property("wi", "add-auth#1.5")
    assert _register(client).status_code == 201

    response = _login(client, email=JAKE["email"], password=JAKE["password"])

    assert response.status_code == 200
    user = response.json()["user"]
    assert user["username"] == "jake"
    assert user["email"] == "jake@jake.jake"
    assert "password" not in user
    assert _current_user(client, f"Token {user['token']}").status_code == 200


def test_current_user_is_the_token_owner(client, record_property):
    record_property("wi", "add-auth#1.5")
    token = _register(client).json()["user"]["token"]
    assert _register(client, username="other", email="other@jake.jake").status_code == 201

    response = _current_user(client, f"Token {token}")

    assert response.status_code == 200
    user = response.json()["user"]
    assert user["username"] == "jake"
    assert user["email"] == "jake@jake.jake"
    assert user["bio"] is None
    assert user["image"] is None
    assert len(user["token"].split(".")) == 3
    assert "password" not in user


def test_token_of_unknown_user_is_invalid(client, record_property):
    record_property("wi", "add-auth#1.5")
    from conduit.core.security import create_token

    response = _current_user(client, f"Token {create_token(2_000_000_000)}")

    assert response.status_code == 401
    assert response.json() == {"errors": {"token": ["is invalid"]}}


# 1.6: şifre düz metin saklanmaz


def test_registered_password_is_not_stored_in_plain_text(client, session, record_property):
    record_property("wi", "add-auth#1.6")
    password = "plain-text-secret-123"
    assert _register(client, password=password).status_code == 201

    from conduit.core.security import verify_password
    from conduit.models.user import User

    row = session.execute(select(User.__table__).where(User.username == "jake")).mappings().one()

    assert all(password not in str(value) for value in row.values())
    assert verify_password(password, row["password_hash"]) is True
