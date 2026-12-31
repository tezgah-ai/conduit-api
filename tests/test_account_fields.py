"""`username` ve `email`: kenar boşluğu, uzunluk sınırı, harf duyarsız teklik ve giriş."""
import os
import secrets
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from sqlalchemy import create_engine, delete, event, insert, make_url, text
from sqlalchemy.exc import IntegrityError

from conduit.core.config import database_url
from conduit.core.database import get_engine

ROOT = Path(__file__).resolve().parents[1]
# `lower()` index'lerinden önceki son revision.
BEFORE_NORMALIZATION = "0009"

JAKE = {"username": "jake", "email": "jake@jake.jake", "password": "jakejake"}
OTHER = {"username": "other", "email": "other@jake.jake", "password": "otherother"}
BLANK = ["can't be blank"]
INVALID = ["is invalid"]
TAKEN = ["has already been taken"]
LONG_USERNAME = ["is too long (maximum is 100 characters)"]
LONG_EMAIL = ["is too long (maximum is 254 characters)"]


def _email(length: int) -> str:
    """64 karakterlik local part'ı olan, toplam `length` karakterlik e-posta."""
    last = "d" * (length - 64 - 1 - 64 - 64 - len(".com"))
    email = f"{'a' * 64}@{'b' * 63}.{'c' * 63}.{last}.com"
    assert len(email) == length
    return email


def _post(client, **overrides):
    return client.post("/api/users", json={"user": {**JAKE, **overrides}})


def _register(client, data=JAKE):
    """Kullanıcıyı kaydeder ve `Authorization` header'ını döner."""
    response = client.post("/api/users", json={"user": data})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _login(client, email, password=JAKE["password"]):
    return client.post("/api/users/login", json={"user": {"email": email, "password": password}})


def _put(client, headers, **user):
    return client.put("/api/user", headers=headers, json={"user": user})


def _profile(client, headers):
    user = client.get("/api/user", headers=headers).json()["user"]
    user.pop("token")
    return user


# 1.1: ortak alan kuralı


def test_register_strips_username_and_email_but_not_password(client, record_property):
    record_property("wi", "normalize-account-fields#1.1")
    password = "  jake jake  "

    response = _post(client, username="  JakeDoe  ", email="  Jake.Doe@jake.jake  ", password=password)

    assert response.status_code == 201
    assert response.json()["user"]["username"] == "JakeDoe"
    assert response.json()["user"]["email"] == "Jake.Doe@jake.jake"
    assert _login(client, "Jake.Doe@jake.jake", password).status_code == 200
    assert _login(client, "Jake.Doe@jake.jake", password.strip()).status_code == 401


def test_update_strips_username_and_email_but_not_other_fields(client, record_property):
    record_property("wi", "normalize-account-fields#1.1")
    headers = _register(client)

    response = _put(
        client,
        headers,
        username="  JakeNew  ",
        email="  Jake.New@jake.jake  ",
        password="  new password  ",
        bio="  bio  ",
        image="  https://example.com/jake.png  ",
    )

    assert response.status_code == 200
    expected = {
        "username": "JakeNew",
        "email": "Jake.New@jake.jake",
        "bio": "  bio  ",
        "image": "  https://example.com/jake.png  ",
        "hideCovers": False,
        "acceptsQuestions": True,
        "links": [],
        "notificationPreferences": dict.fromkeys(
            ("follow", "comment", "reply", "mention", "favorite", "article", "announcement", "recommendation", "goal"),
            True,
        ),
    }
    assert _profile(client, headers) == expected
    assert _login(client, "Jake.New@jake.jake", "  new password  ").status_code == 200


def test_register_rejects_whitespace_only_values_as_blank(client, record_property):
    record_property("wi", "normalize-account-fields#1.1")

    response = _post(client, username="   ", email="   ")

    assert response.status_code == 422
    assert response.json() == {"errors": {"username": BLANK, "email": BLANK}}


def test_update_rejects_whitespace_only_values_and_changes_nothing(client, record_property):
    record_property("wi", "normalize-account-fields#1.1")
    headers = _register(client)
    before = _profile(client, headers)

    response = _put(client, headers, username="   ", email="   ", bio="yeni")

    assert response.status_code == 422
    assert response.json() == {"errors": {"username": BLANK, "email": BLANK}}
    assert _profile(client, headers) == before


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("username", "u" * 101, LONG_USERNAME),
        ("username", "ç" * 101, LONG_USERNAME),
        ("email", _email(255), LONG_EMAIL),
        # Uzunluk, e-posta biçiminden önce kontrol edilir.
        ("email", "x" * 255, LONG_EMAIL),
    ],
    ids=["username", "non-ascii-username", "email", "email-without-format"],
)
def test_register_rejects_too_long_value(client, record_property, field, value, message):
    record_property("wi", "normalize-account-fields#1.1")

    response = _post(client, **{field: value})

    assert response.status_code == 422
    assert response.json() == {"errors": {field: message}}


def test_update_rejects_too_long_values_and_changes_nothing(client, record_property):
    record_property("wi", "normalize-account-fields#1.1")
    headers = _register(client)
    before = _profile(client, headers)

    response = _put(client, headers, username="u" * 101, email=_email(255), bio="yeni")

    assert response.status_code == 422
    assert response.json() == {"errors": {"username": LONG_USERNAME, "email": LONG_EMAIL}}
    assert _profile(client, headers) == before


# 1.2: girişte kenar boşluğu


def test_login_strips_email_before_format_check(client, record_property):
    record_property("wi", "normalize-account-fields#1.2")
    _register(client)

    response = _login(client, "  jake@jake.jake  ")

    assert response.status_code == 200
    assert response.json()["user"]["email"] == "jake@jake.jake"


# 1.3: harf duyarsız teklik ve giriş


@pytest.mark.parametrize(
    ("overrides", "errors"),
    [
        ({"username": "JAKE", "email": "new@jake.jake"}, {"username": TAKEN}),
        ({"username": "new", "email": "Jake@JAKE.jake"}, {"email": TAKEN}),
        ({"username": " JAKE ", "email": " JAKE@JAKE.JAKE "}, {"username": TAKEN, "email": TAKEN}),
    ],
    ids=["username", "email", "both-padded"],
)
def test_register_conflicts_ignoring_case(client, record_property, overrides, errors):
    record_property("wi", "normalize-account-fields#1.3")
    _register(client)

    response = _post(client, **overrides)

    assert response.status_code == 409
    assert response.json() == {"errors": errors}


def test_login_ignores_email_case_and_returns_stored_values(client, record_property):
    record_property("wi", "normalize-account-fields#1.3")
    _register(client, {**JAKE, "username": "JakeDoe", "email": "Jake.Doe@jake.jake"})

    response = _login(client, " jake.doe@JAKE.JAKE ")

    assert response.status_code == 200
    assert response.json()["user"]["username"] == "JakeDoe"
    assert response.json()["user"]["email"] == "Jake.Doe@jake.jake"


@pytest.mark.parametrize(
    ("changes", "errors"),
    [
        ({"username": "OTHER"}, {"username": TAKEN}),
        ({"email": "OTHER@JAKE.JAKE"}, {"email": TAKEN}),
    ],
    ids=["username", "email"],
)
def test_update_conflicts_ignoring_case_and_changes_nothing(client, record_property, changes, errors):
    record_property("wi", "normalize-account-fields#1.3")
    _register(client, OTHER)
    headers = _register(client)
    before = _profile(client, headers)

    response = _put(client, headers, bio="yeni", **changes)

    assert response.status_code == 409
    assert response.json() == {"errors": errors}
    assert _profile(client, headers) == before


@pytest.mark.parametrize(
    ("field", "value", "rival"),
    [
        ("username", "Jake", {"username": "jake", "email": "new@jake.jake"}),
        ("email", "Jake@Jake.JAKE", {"username": "new", "email": "jake@jake.jake"}),
    ],
    ids=["username", "email"],
)
def test_update_can_change_case_of_own_value(client, record_property, field, value, rival):
    record_property("wi", "normalize-account-fields#1.3")
    headers = _register(client)

    response = _put(client, headers, **{field: value})

    assert response.status_code == 200
    assert response.json()["user"][field] == value
    # Yeni yazımıyla saklanan değer, başka harflerle de kullanılmış sayılır.
    assert _post(client, **rival).status_code == 409


# 1.4: profil, takip ve makale filtreleri birebir eşleşir


def test_profile_follow_and_article_filters_still_match_username_exactly(client, record_property):
    record_property("wi", "normalize-account-fields#1.4")
    headers = _register(client)
    other = _register(client, OTHER)
    article = {"title": "Başlık", "description": "Açıklama", "body": "Gövde"}
    created = client.post("/api/articles", headers=headers, json={"article": article})
    assert created.status_code == 201
    slug = created.json()["article"]["slug"]
    assert client.post(f"/api/articles/{slug}/favorite", headers=headers).status_code == 200
    # Teklik harfe duyarsızdır ...
    assert _post(client, username="JAKE", email="new@jake.jake").status_code == 409

    # ... ama aşağıdaki aramalar değildir.
    assert client.get("/api/profiles/jake").status_code == 200
    assert client.get("/api/profiles/JAKE").status_code == 404
    assert client.post("/api/profiles/JAKE/follow", headers=other).status_code == 404
    for name in ("author", "favorited"):
        assert client.get("/api/articles", params={name: "jake"}).json()["articlesCount"] == 1
        assert client.get("/api/articles", params={name: "JAKE"}).json()["articlesCount"] == 0


# 1.5: migration ve model


@pytest.fixture
def scratch() -> Iterator[str]:
    """Boş, geçici bir schema'ya bağlanan veritabanı adresi."""
    schema = f"account_fields_{secrets.token_hex(4)}"
    admin = create_engine(database_url())
    with admin.begin() as conn:
        conn.execute(text(f"CREATE SCHEMA {schema}"))
    url = make_url(database_url()).update_query_dict({"options": f"-csearch_path={schema}"})
    try:
        yield url.render_as_string(hide_password=False)
    finally:
        with admin.begin() as conn:
            conn.execute(text(f"DROP SCHEMA {schema} CASCADE"))
        admin.dispose()


def _upgrade(url: str, revision: str) -> None:
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", revision],
        cwd=ROOT,
        env={**os.environ, "DATABASE_URL": url},
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr


INSERT_USER = text("INSERT INTO users (username, email, password_hash) VALUES (:username, :email, 'x')")
CASE_VARIANTS = [
    {"username": "MIXED", "email": "new@jake.jake"},
    {"username": "new", "email": "mixed@jake.jake"},
]


def test_migration_keeps_data_and_rejects_case_variants(scratch, record_property):
    record_property("wi", "normalize-account-fields#1.5")
    _upgrade(scratch, BEFORE_NORMALIZATION)
    engine = create_engine(scratch)
    try:
        with engine.begin() as conn:
            conn.execute(INSERT_USER, {"username": "MiXed", "email": "MiXed@Jake.JAKE"})

        _upgrade(scratch, "head")

        with engine.connect() as conn:
            rows = conn.execute(text("SELECT username, email FROM users")).all()
        assert [tuple(row) for row in rows] == [("MiXed", "MiXed@Jake.JAKE")]
        for values in CASE_VARIANTS:
            with pytest.raises(IntegrityError):
                with engine.begin() as conn:
                    conn.execute(INSERT_USER, values)
    finally:
        engine.dispose()


def test_user_model_declares_case_insensitive_uniqueness(scratch, record_property):
    record_property("wi", "normalize-account-fields#1.5")
    from conduit.models.user import User

    engine = create_engine(scratch)
    try:
        User.metadata.create_all(engine, tables=[User.__table__])
        with engine.begin() as conn:
            conn.execute(INSERT_USER, {"username": "MiXed", "email": "MiXed@Jake.JAKE"})

        for values in CASE_VARIANTS:
            with pytest.raises(IntegrityError):
                with engine.begin() as conn:
                    conn.execute(INSERT_USER, values)
    finally:
        engine.dispose()


# 1.6: aynı anda gelen istekler


@contextmanager
def _taken_just_before(statement_prefix: str, rival: dict[str, str]) -> Iterator[None]:
    """Teklik kontrolünden sonra, yazmadan hemen önce başka bir bağlantı `rival` değerlerini alır.

    Rival satır gerçekten commit edilir ve çıkışta silinir.
    """
    from conduit.models.user import User

    engine = get_engine()
    taken = []

    def take_value(conn, cursor, statement, parameters, context, executemany):
        if taken or not statement.lstrip().upper().startswith(statement_prefix):
            return
        taken.append(True)
        with engine.begin() as other:
            other.execute(insert(User).values(**rival, password_hash="x"))

    event.listen(engine, "before_cursor_execute", take_value)
    try:
        yield
    finally:
        event.remove(engine, "before_cursor_execute", take_value)
        with engine.begin() as other:
            other.execute(delete(User).where(User.username == rival["username"]))


def _unique_user(prefix: str) -> dict[str, str]:
    # Commit edilen satır başka koşularla çakışmasın diye değerler her seferinde farklıdır.
    name = f"{prefix}-{secrets.token_hex(8)}"
    return {"username": name, "email": f"{name}@jake.jake"}


@pytest.mark.parametrize("field", ["username", "email"])
def test_register_returns_conflict_when_case_variant_is_taken_concurrently(client, record_property, field):
    record_property("wi", "normalize-account-fields#1.6")
    rival = _unique_user("rival")
    data = {**_unique_user("late"), field: rival[field].upper()}

    with _taken_just_before("INSERT INTO USERS", rival):
        response = client.post("/api/users", json={"user": {**data, "password": "jakejake"}})

        assert response.status_code == 409
        assert response.json() == {"errors": {field: TAKEN}}


@pytest.mark.parametrize("field", ["username", "email"])
def test_update_returns_conflict_when_case_variant_is_taken_concurrently(client, record_property, field):
    record_property("wi", "normalize-account-fields#1.6")
    headers = _register(client)
    before = _profile(client, headers)
    rival = _unique_user("rival")

    with _taken_just_before("UPDATE USERS", rival):
        response = _put(client, headers, bio="yeni", **{field: rival[field].upper()})

        assert response.status_code == 409
        assert response.json() == {"errors": {field: TAKEN}}
        assert _profile(client, headers) == before


# 1.7: sınır değerleri ve veritabanı kısıtı


def test_register_accepts_values_at_length_limits_after_stripping(client, record_property):
    record_property("wi", "normalize-account-fields#1.7")
    username, email = "ç" * 100, _email(254)

    response = _post(client, username=f"  {username}  ", email=f"  {email}  ")

    assert response.status_code == 201
    assert response.json()["user"]["username"] == username
    assert response.json()["user"]["email"] == email


def test_register_rejects_huge_username_without_server_error(client, record_property):
    record_property("wi", "normalize-account-fields#1.7")

    response = _post(client, username=secrets.token_hex(50_000))

    assert response.status_code == 422
    assert response.json() == {"errors": {"username": LONG_USERNAME}}


@pytest.mark.parametrize(
    ("username", "email"),
    [
        ("CASE-USER", "other@jake.jake"),
        ("other-user", "CASE-USER@JAKE.JAKE"),
    ],
    ids=["username", "email"],
)
def test_database_rejects_second_row_differing_only_in_case(session, record_property, username, email):
    record_property("wi", "normalize-account-fields#1.7")
    from conduit.models.user import User

    session.add(User(username="case-user", email="case-user@jake.jake", password_hash="x"))
    session.commit()

    session.add(User(username=username, email=email, password_hash="x"))
    with pytest.raises(IntegrityError):
        session.commit()
