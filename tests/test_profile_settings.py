"""`PUT /api/user`: güncelleme doğrulaması, teklik ve endpoint."""
from uuid import uuid4

import pytest
from sqlalchemy import delete, event, insert, select

from conduit.core.database import get_engine
from conduit.core.errors import ApiError

JAKE = {"username": "jake", "email": "jake@jake.jake", "password": "jakejake"}
OTHER = {"username": "other", "email": "other@jake.jake", "password": "otherother"}
BLANK = ["can't be blank"]
INVALID = ["is invalid"]
TAKEN = ["has already been taken"]


# 1.1: güncelleme doğrulaması


@pytest.mark.parametrize(
    ("user", "fields"),
    [
        ({}, {}),
        ({"bio": "I like to skateboard"}, {"bio": "I like to skateboard"}),
        (
            {"username": "JaKe", "email": "Jake.Doe@Jake.JAKE", "password": "newpassword"},
            {"username": "JaKe", "email": "Jake.Doe@Jake.JAKE", "password": "newpassword"},
        ),
        ({"image": "https://example.com/jake.png"}, {"image": "https://example.com/jake.png"}),
        ({"bio": "", "image": None}, {"bio": None, "image": None}),
        ({"bio": None, "image": ""}, {"bio": None, "image": None}),
        ({"bio": "yeni", "id": 1, "password_hash": "x"}, {"bio": "yeni"}),
    ],
    ids=["empty", "only-bio", "credentials", "only-image", "blank-and-null", "null-and-blank", "unknown-fields"],
)
def test_update_validation_returns_only_sent_fields(record_property, user, fields):
    record_property("wi", "add-profile-settings#1.1")
    from conduit.services.validation import validate_user_update

    assert validate_user_update({"user": user}) == fields


@pytest.mark.parametrize(
    ("user", "errors"),
    [
        ({"email": "", "username": None, "password": ""}, {"email": BLANK, "username": BLANK, "password": BLANK}),
        ({"email": None, "username": "", "password": None}, {"email": BLANK, "username": BLANK, "password": BLANK}),
        ({"email": "not-an-email", "bio": 5}, {"email": INVALID, "bio": INVALID}),
        ({"username": 5, "password": ["x"], "image": False}, {"username": INVALID, "password": INVALID, "image": INVALID}),
        ({"email": 0}, {"email": INVALID}),
    ],
    ids=["blank-and-null", "null-and-blank", "bad-email-and-bio", "non-string", "zero-email"],
)
def test_update_validation_errors(record_property, user, errors):
    record_property("wi", "add-profile-settings#1.1")
    from conduit.services.validation import validate_user_update

    with pytest.raises(ApiError) as raised:
        validate_user_update({"user": user})

    assert raised.value.status_code == 422
    assert raised.value.errors == errors


# 1.2: teklik


def _create(session, data):
    from conduit.services.users import register

    return register(session, {"user": data})


def _stored(session, user_id):
    """İstek session'ı kapanınca veritabanında kalan kullanıcı."""
    from conduit.models.user import User

    session.rollback()
    session.expire_all()
    return session.get(User, user_id)


def test_update_accepts_own_username_and_email(session, record_property):
    record_property("wi", "add-profile-settings#1.2")
    from conduit.services.users import update

    user = _create(session, JAKE)
    user_id = user.id

    update(session, user, {"user": {"username": "jake", "email": "jake@jake.jake", "bio": "yeni"}})

    stored = _stored(session, user_id)
    assert (stored.username, stored.email, stored.bio) == ("jake", "jake@jake.jake", "yeni")


@pytest.mark.parametrize(
    ("changes", "errors"),
    [
        ({"username": "other"}, {"username": TAKEN}),
        ({"email": "other@jake.jake"}, {"email": TAKEN}),
        ({"username": "other", "email": "other@jake.jake"}, {"username": TAKEN, "email": TAKEN}),
    ],
    ids=["username", "email", "both"],
)
def test_update_rejects_values_of_another_user(session, record_property, changes, errors):
    record_property("wi", "add-profile-settings#1.2")
    from conduit.services.users import update

    _create(session, OTHER)
    user = _create(session, JAKE)
    user_id = user.id

    with pytest.raises(ApiError) as raised:
        update(session, user, {"user": {**changes, "bio": "yeni"}})

    assert raised.value.status_code == 409
    assert raised.value.errors == errors
    stored = _stored(session, user_id)
    assert (stored.username, stored.email, stored.bio) == ("jake", "jake@jake.jake", None)


@pytest.mark.parametrize("field", ["username", "email"])
def test_update_returns_conflict_when_value_is_taken_concurrently(session, record_property, field):
    record_property("wi", "add-profile-settings#1.2")
    from conduit.models.user import User
    from conduit.services.users import update

    user = _create(session, JAKE)
    user_id = user.id
    # Bu satır gerçekten commit edilir (sonda silinir); bu yüzden değerleri her koşuda farklıdır.
    suffix = uuid4().hex
    rival = {"username": f"rival-{suffix}", "email": f"rival-{suffix}@jake.jake"}
    engine = get_engine()
    taken = []

    def take_value(conn, cursor, statement, parameters, context, executemany):
        """Teklik kontrolünden sonra, UPDATE'ten hemen önce başka bir bağlantı değeri alır."""
        if taken or not statement.lstrip().upper().startswith("UPDATE USERS"):
            return
        taken.append(True)
        with engine.begin() as other:
            other.execute(insert(User).values(**rival, password_hash="x"))

    event.listen(engine, "before_cursor_execute", take_value)
    try:
        with pytest.raises(ApiError) as raised:
            update(session, user, {"user": {field: rival[field], "bio": "yeni"}})

        assert raised.value.status_code == 409
        assert raised.value.errors == {field: TAKEN}
        stored = _stored(session, user_id)
        assert (stored.username, stored.email, stored.bio) == ("jake", "jake@jake.jake", None)
    finally:
        event.remove(engine, "before_cursor_execute", take_value)
        with engine.begin() as other:
            other.execute(delete(User).where(User.username == rival["username"]))


# 1.3: endpoint


def _register(client, data=JAKE):
    """Kullanıcıyı kaydeder ve `Authorization` header'ını döner."""
    response = client.post("/api/users", json={"user": data})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _put(client, headers, **user):
    return client.put("/api/user", headers=headers, json={"user": user})


def _profile(client, headers):
    user = client.get("/api/user", headers=headers).json()["user"]
    user.pop("token")
    return user


def _login_status(client, password):
    credentials = {"email": JAKE["email"], "password": password}
    return client.post("/api/users/login", json={"user": credentials}).status_code


def test_put_user_changes_sent_fields_and_returns_user(client, record_property):
    record_property("wi", "add-profile-settings#1.3")
    headers = _register(client)

    response = _put(client, headers, bio="I like to skateboard", image="https://example.com/jake.png")

    assert response.status_code == 200
    user = response.json()["user"]
    token = user.pop("token")
    expected = {
        "username": "jake",
        "email": "jake@jake.jake",
        "bio": "I like to skateboard",
        "image": "https://example.com/jake.png",
        "hideCovers": False,
        "acceptsQuestions": True,
        "links": [],
        "notificationPreferences": dict.fromkeys(
            ("follow", "comment", "reply", "mention", "favorite", "article", "announcement", "recommendation", "goal"),
            True,
        ),
    }
    assert user == expected
    assert _profile(client, {"Authorization": f"Token {token}"}) == expected
    assert _login_status(client, JAKE["password"]) == 200


def test_put_user_clears_bio_and_image(client, record_property):
    record_property("wi", "add-profile-settings#1.3")
    headers = _register(client)
    assert _put(client, headers, bio="bio", image="https://example.com/jake.png").status_code == 200

    response = _put(client, headers, bio="", image=None)

    assert response.status_code == 200
    assert response.json()["user"]["bio"] is None
    assert response.json()["user"]["image"] is None
    profile = _profile(client, headers)
    assert profile["bio"] is None
    assert profile["image"] is None


def test_put_user_with_empty_user_changes_nothing(client, record_property):
    record_property("wi", "add-profile-settings#1.3")
    headers = _register(client)
    before = _profile(client, headers)

    response = _put(client, headers)

    assert response.status_code == 200
    assert _profile(client, headers) == before
    assert _login_status(client, JAKE["password"]) == 200


def test_put_user_hashes_new_password(client, session, record_property):
    record_property("wi", "add-profile-settings#1.3")
    from conduit.core.security import verify_password
    from conduit.models.user import User

    headers = _register(client)
    password = "plain-text-secret-456"

    response = _put(client, headers, password=password)

    assert response.status_code == 200
    assert "password" not in response.json()["user"]
    row = session.execute(select(User.__table__).where(User.username == "jake")).mappings().one()
    assert all(password not in str(value) for value in row.values())
    assert verify_password(password, row["password_hash"]) is True
    assert _login_status(client, password) == 200
    assert _login_status(client, JAKE["password"]) == 401


@pytest.mark.parametrize(
    ("headers", "message"),
    [
        ({}, "is missing"),
        ({"Authorization": "Token abc.def.ghi"}, "is invalid"),
    ],
    ids=["no-header", "bad-token"],
)
def test_put_user_checks_identity_before_fields(client, record_property, headers, message):
    record_property("wi", "add-profile-settings#1.3")

    response = _put(client, headers, email="not-an-email")

    assert response.status_code == 401
    assert response.json() == {"errors": {"token": [message]}}


def test_put_user_checks_fields_before_uniqueness(client, record_property):
    record_property("wi", "add-profile-settings#1.3")
    _register(client, OTHER)
    headers = _register(client)
    before = _profile(client, headers)

    response = _put(client, headers, username="other", email="not-an-email", bio="yeni")

    assert response.status_code == 422
    assert response.json() == {"errors": {"email": INVALID}}
    assert _profile(client, headers) == before


def test_put_user_returns_conflict_and_changes_nothing(client, record_property):
    record_property("wi", "add-profile-settings#1.3")
    _register(client, OTHER)
    headers = _register(client)
    before = _profile(client, headers)

    response = _put(client, headers, username="other", bio="yeni", password="newpassword")

    assert response.status_code == 409
    assert response.json() == {"errors": {"username": TAKEN}}
    assert _profile(client, headers) == before
    assert _login_status(client, JAKE["password"]) == 200
