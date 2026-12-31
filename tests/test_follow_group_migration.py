"""Yazar gruplarının (`FollowGroup`, `FollowGroupMember` modelleri) migration'ı ve silmeyle temizlenmesi."""
import os
import secrets
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import create_engine, delete, func, make_url, select, text
from sqlalchemy.orm import Session

from conduit.core.config import database_url
from conduit.models.follow import Follow

ROOT = Path(__file__).resolve().parents[1]
# Yazar gruplarından önceki son revision.
BEFORE_FOLLOW_GROUPS = "0053"


@pytest.fixture
def scratch() -> Iterator[str]:
    """Boş, geçici bir schema'ya bağlanan veritabanı adresi."""
    schema = f"follow_group_migration_{secrets.token_hex(4)}"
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


def test_migration_adds_empty_group_tables_and_keeps_existing_follows(scratch, record_property):
    record_property("wi", "add-follow-groups#1.1")
    _upgrade(scratch, BEFORE_FOLLOW_GROUPS)
    engine = create_engine(scratch)
    try:
        with engine.begin() as conn:
            ids = [
                conn.execute(
                    text(
                        "INSERT INTO users (username, email, password_hash) "
                        "VALUES (:name, :email, 'x') RETURNING id"
                    ),
                    {"name": name, "email": f"{name}@jake.jake"},
                ).scalar_one()
                for name in ("reader", "author")
            ]
            conn.execute(
                text("INSERT INTO follows (follower_id, followed_id) VALUES (:reader, :author)"),
                {"reader": ids[0], "author": ids[1]},
            )

        _upgrade(scratch, "head")

        from conduit.models.follow_group import FollowGroup, FollowGroupMember

        with Session(engine) as session:
            assert session.scalar(select(func.count()).select_from(FollowGroup)) == 0
            assert session.scalar(select(func.count()).select_from(FollowGroupMember)) == 0
        with engine.connect() as conn:
            rows = conn.execute(text("SELECT follower_id, followed_id FROM follows")).all()
    finally:
        engine.dispose()

    assert [tuple(row) for row in rows] == [tuple(ids)]


def _register(client, username):
    user = {"username": username, "email": f"{username}@jake.jake", "password": "jakejake"}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _group(client, headers, name, *authors):
    response = client.post("/api/user/groups", headers=headers, json={"group": {"name": name}})
    assert response.status_code == 201
    group_id = response.json()["group"]["id"]
    for author in authors:
        assert client.post(f"/api/user/groups/{group_id}/authors/{author}", headers=headers).status_code == 200
    return group_id


def _counts(connection):
    """Bütün grup ve üyelik kayıtlarının sayıları."""
    from conduit.models.follow_group import FollowGroup, FollowGroupMember

    return tuple(
        connection.execute(select(func.count()).select_from(model)).scalar_one()
        for model in (FollowGroup, FollowGroupMember)
    )


def _world(client):
    """`reader`ın iki grubu (`author` ve `second`; yalnızca `author`), `other`ın bir grubu (`author`)."""
    headers = {name: _register(client, name) for name in ("author", "second", "reader", "other")}
    for follower, followed in (("reader", "author"), ("reader", "second"), ("other", "author")):
        assert client.post(f"/api/profiles/{followed}/follow", headers=headers[follower]).status_code == 200
    first = _group(client, headers["reader"], "Yemek", "author", "second")
    _group(client, headers["reader"], "İş", "author")
    _group(client, headers["other"], "Yemek", "author")
    return headers, first


def test_database_removes_memberships_together_with_the_follow(client, connection, record_property):
    record_property("wi", "add-follow-groups#1.1")
    _world(client)
    assert _counts(connection) == (3, 4)
    reader_id = connection.execute(text("SELECT id FROM users WHERE username = 'reader'")).scalar_one()

    # Uygulama kodu çalışmadan, yalnızca takip kayıtları silinir.
    connection.execute(delete(Follow).where(Follow.follower_id == reader_id))

    assert _counts(connection) == (3, 1)


def test_deleting_a_group_removes_only_its_memberships(client, connection, record_property):
    record_property("wi", "add-follow-groups#1.1")
    headers, group_id = _world(client)
    assert _counts(connection) == (3, 4)

    assert client.delete(f"/api/user/groups/{group_id}", headers=headers["reader"]).status_code == 204

    assert _counts(connection) == (2, 2)


@pytest.mark.parametrize(
    ("deleted", "expected"),
    # `reader`: yalnızca `other`ın grubu ve üyeliği; `author`: gruplar durur, yalnızca `second` üyeliği.
    [("reader", (1, 1)), ("author", (3, 1))],
)
def test_deleting_an_account_removes_its_groups_and_memberships(
    client, connection, record_property, deleted, expected
):
    record_property("wi", "add-follow-groups#1.6")
    headers, _ = _world(client)
    assert _counts(connection) == (3, 4)

    response = client.request("DELETE", "/api/user", headers=headers[deleted], json={"user": {"password": "jakejake"}})

    assert response.status_code == 204
    assert _counts(connection) == expected
