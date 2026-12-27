"""Engel kaydının (`blocks` tablosu, `Block` modeli) migration'ı, tekilliği ve hesap silmeyle temizlenmesi."""
import os
import secrets
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import create_engine, func, insert, make_url, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from conduit.core.config import database_url

ROOT = Path(__file__).resolve().parents[1]
# Engel kaydından önceki son revision.
BEFORE_BLOCKING = "0016"


@pytest.fixture
def scratch() -> Iterator[str]:
    """Boş, geçici bir schema'ya bağlanan veritabanı adresi."""
    schema = f"user_block_migration_{secrets.token_hex(4)}"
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


def test_migration_adds_empty_blocks_and_keeps_existing_users(scratch, record_property):
    record_property("wi", "add-user-blocking#1.1")
    _upgrade(scratch, BEFORE_BLOCKING)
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
                for name in ("ali", "veli")
            ]

        _upgrade(scratch, "head")

        from conduit.models.block import Block

        with Session(engine) as session:
            assert session.scalar(select(func.count()).select_from(Block)) == 0
            session.add(Block(blocker_id=ids[0], blocked_id=ids[1]))
            session.commit()
            assert session.scalar(select(func.count()).select_from(Block)) == 1
        with engine.connect() as conn:
            names = list(conn.scalars(text("SELECT username FROM users ORDER BY username")))
    finally:
        engine.dispose()

    assert names == ["ali", "veli"]


def test_block_pair_is_unique_per_direction(session, record_property):
    record_property("wi", "add-user-blocking#1.1")
    from conduit.models.block import Block
    from conduit.models.user import User

    ali, veli = (
        User(username=f"block-model-{n}", email=f"block-model-{n}@jake.jake", password_hash="x") for n in (1, 2)
    )
    session.add_all([ali, veli])
    session.commit()
    ali_id, veli_id = ali.id, veli.id
    # Ters yön ayrı bir kayıttır.
    session.add_all([Block(blocker_id=ali_id, blocked_id=veli_id), Block(blocker_id=veli_id, blocked_id=ali_id)])
    session.commit()
    session.expunge_all()

    session.add(Block(blocker_id=ali_id, blocked_id=veli_id))
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()

    assert session.scalar(select(func.count()).select_from(Block)) == 2


@pytest.mark.parametrize("deleted", ["blocker", "blocked"])
def test_deleting_either_account_removes_block_record(client, connection, record_property, deleted):
    record_property("wi", "add-user-blocking#1.1")
    from conduit.models.block import Block
    from conduit.models.user import User

    headers = {}
    for name in ("blocker", "blocked"):
        user = {"username": name, "email": f"{name}@jake.jake", "password": "jakejake"}
        response = client.post("/api/users", json={"user": user})
        assert response.status_code == 201
        headers[name] = {"Authorization": f"Token {response.json()['user']['token']}"}
    ids = dict(connection.execute(select(User.username, User.id).where(User.username.in_(headers))).all())
    connection.execute(insert(Block).values(blocker_id=ids["blocker"], blocked_id=ids["blocked"]))

    response = client.request("DELETE", "/api/user", headers=headers[deleted], json={"user": {"password": "jakejake"}})

    assert response.status_code == 204
    assert connection.execute(select(func.count()).select_from(Block)).scalar_one() == 0
