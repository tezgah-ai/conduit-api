"""Kapak tercihi (`hideCovers`): migration, saklama, `PUT /api/user` doğrulaması, cevaplar ve dışa aktarma."""
import os
import secrets
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect, make_url, select, text

from conduit.core.config import database_url
from conduit.models.user import User

ROOT = Path(__file__).resolve().parents[1]
# Kapak tercihinden önceki son revision.
BEFORE_COVER_PREFERENCE = "0022"
INVALID = ["is invalid"]
PASSWORD = "jakejake"


@pytest.fixture
def scratch() -> Iterator[tuple[str, str]]:
    """Boş, geçici bir schema'ya bağlanan veritabanı adresi ve schema adı."""
    schema = f"cover_preference_migration_{secrets.token_hex(4)}"
    admin = create_engine(database_url())
    with admin.begin() as conn:
        conn.execute(text(f"CREATE SCHEMA {schema}"))
    url = make_url(database_url()).update_query_dict({"options": f"-csearch_path={schema}"})
    try:
        yield url.render_as_string(hide_password=False), schema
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


def _insert_user(engine, username):
    """Tercih sütununu vermeden kullanıcı ekler."""
    with engine.begin() as conn:
        conn.execute(
            text("INSERT INTO users (username, email, password_hash) VALUES (:username, :email, 'x')"),
            {"username": username, "email": f"{username}@jake.jake"},
        )


def _register(client, username="jake", **extra):
    """Kullanıcıyı kaydeder; `Authorization` header'ını döner."""
    user = {"username": username, "email": f"{username}@jake.jake", "password": PASSWORD, **extra}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _put(client, headers, **user):
    return client.put("/api/user", headers=headers, json={"user": user})


def _current(client, headers):
    response = client.get("/api/user", headers=headers)
    assert response.status_code == 200
    return response.json()["user"]


def _login(client, username="jake"):
    credentials = {"email": f"{username}@jake.jake", "password": PASSWORD}
    response = client.post("/api/users/login", json={"user": credentials})
    assert response.status_code == 200
    return response.json()["user"]


def _stored(session, username="jake"):
    session.expire_all()
    return session.scalars(select(User.hide_covers).where(User.username == username)).one()


# 1.1: sütun ve migration


def test_migration_adds_required_column_with_false_for_existing_accounts(scratch, record_property):
    record_property("wi", "add-cover-toggle#1.1")
    url, schema = scratch
    _upgrade(url, BEFORE_COVER_PREFERENCE)
    engine = create_engine(url)
    try:
        _insert_user(engine, "eski")

        _upgrade(url, "head")

        _insert_user(engine, "yeni")
        columns = {column["name"]: column for column in inspect(engine).get_columns("users", schema=schema)}
        assert "hide_covers" in columns
        with engine.connect() as conn:
            rows = conn.execute(text("SELECT username, hide_covers FROM users ORDER BY username")).all()
    finally:
        engine.dispose()

    assert columns["hide_covers"]["nullable"] is False
    assert [tuple(row) for row in rows] == [("eski", False), ("yeni", False)]


def test_new_account_stores_false_preference(client, session, record_property):
    record_property("wi", "add-cover-toggle#1.1")
    _register(client)

    assert _stored(session) is False


# 1.2: doğrulama ve güncelleme


@pytest.mark.parametrize("value", [True, False])
def test_put_user_saves_boolean_preference(client, session, record_property, value):
    record_property("wi", "add-cover-toggle#1.2")
    headers = _register(client)
    assert _put(client, headers, hideCovers=not value).status_code == 200

    response = _put(client, headers, hideCovers=value)

    assert response.status_code == 200
    assert response.json()["user"]["hideCovers"] is value
    assert _current(client, headers)["hideCovers"] is value
    assert _stored(session) is value


def test_put_user_without_preference_keeps_it(client, session, record_property):
    record_property("wi", "add-cover-toggle#1.2")
    headers = _register(client)
    assert _put(client, headers, hideCovers=True).status_code == 200

    for fields in ({"bio": "yeni"}, {}):
        response = _put(client, headers, **fields)

        assert response.status_code == 200
        assert response.json()["user"]["hideCovers"] is True

    assert _stored(session) is True


@pytest.mark.parametrize(
    "value",
    [None, "true", "false", "", "x", 0, 1, 1.0, [], [True], {}],
    ids=["null", "true-text", "false-text", "blank", "text", "zero", "one", "float", "list", "bool-list", "object"],
)
@pytest.mark.parametrize("before", [False, True], ids=["from-false", "from-true"])
def test_put_user_rejects_non_boolean_preference_and_changes_nothing(client, session, record_property, before, value):
    record_property("wi", "add-cover-toggle#1.2")
    headers = _register(client)
    assert _put(client, headers, hideCovers=before).status_code == 200

    response = _put(client, headers, hideCovers=value, bio="yeni")

    assert response.status_code == 422
    assert response.json() == {"errors": {"hideCovers": INVALID}}
    user = _current(client, headers)
    assert user["bio"] is None
    assert user["hideCovers"] is before
    assert _stored(session) is before


def test_put_user_reports_preference_with_other_invalid_fields(client, session, record_property):
    record_property("wi", "add-cover-toggle#1.2")
    headers = _register(client)

    response = _put(client, headers, email="not-an-email", hideCovers="true")

    assert response.status_code == 422
    assert response.json() == {"errors": {"email": INVALID, "hideCovers": INVALID}}
    assert _stored(session) is False


def test_put_user_with_other_invalid_field_does_not_save_preference(client, session, record_property):
    record_property("wi", "add-cover-toggle#1.2")
    headers = _register(client)

    response = _put(client, headers, email="not-an-email", hideCovers=True)

    assert response.status_code == 422
    assert response.json() == {"errors": {"email": INVALID}}
    assert _stored(session) is False


def test_preference_of_one_account_does_not_change_others(client, session, record_property):
    record_property("wi", "add-cover-toggle#1.2")
    headers = _register(client)
    _register(client, "veli")

    assert _put(client, headers, hideCovers=True).status_code == 200

    assert _stored(session, "jake") is True
    assert _stored(session, "veli") is False


# 1.3: cevaplar ve dışa aktarma


def test_every_user_response_has_preference(client, record_property):
    record_property("wi", "add-cover-toggle#1.3")
    account = {"username": "jake", "email": "jake@jake.jake", "password": PASSWORD}

    registered = client.post("/api/users", json={"user": account})

    assert registered.status_code == 201
    assert registered.json()["user"]["hideCovers"] is False
    headers = {"Authorization": f"Token {registered.json()['user']['token']}"}
    assert _current(client, headers)["hideCovers"] is False
    assert _login(client)["hideCovers"] is False

    assert _put(client, headers, hideCovers=True).status_code == 200

    assert _current(client, headers)["hideCovers"] is True
    assert _login(client)["hideCovers"] is True


def test_register_ignores_sent_preference(client, record_property):
    record_property("wi", "add-cover-toggle#1.3")

    headers = _register(client, hideCovers=True)

    assert _current(client, headers)["hideCovers"] is False


@pytest.mark.parametrize("value", [True, False])
def test_export_has_preference_at_top_level(client, record_property, value):
    record_property("wi", "add-cover-toggle#1.3")
    headers = _register(client)
    assert _put(client, headers, hideCovers=value).status_code == 200

    response = client.get("/api/user/export", headers=headers)

    assert response.status_code == 200
    body = response.json()
    assert body["hideCovers"] is value
    assert "hideCovers" not in body["user"]


# 1.4: saklama, migration'dan gelen varsayılan ve dışa aktarma birlikte


def test_saved_preference_survives_new_login_and_export(client, record_property):
    record_property("wi", "add-cover-toggle#1.4")
    headers = _register(client)
    assert _put(client, headers, hideCovers=True).status_code == 200

    token = _login(client)["token"]
    fresh = {"Authorization": f"Token {token}"}

    assert _current(client, fresh)["hideCovers"] is True
    assert client.get("/api/user/export", headers=fresh).json()["hideCovers"] is True
