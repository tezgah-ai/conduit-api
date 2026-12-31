"""Sessize alınan yazar tablosunun (`AuthorMute` modeli) migration'ı, benzersizliği ve hesapla birlikte silinmesi."""
import os
import secrets
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import create_engine, delete, func, make_url, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from conduit.core.config import database_url

ROOT = Path(__file__).resolve().parents[1]
# Yazar sessize almadan önceki son revision.
BEFORE_AUTHOR_MUTES = "0049"
PASSWORD = "jakejake"


@pytest.fixture
def scratch() -> Iterator[str]:
    """Boş, geçici bir schema'ya bağlanan veritabanı adresi."""
    schema = f"author_mute_migration_{secrets.token_hex(4)}"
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


def test_migration_adds_empty_author_mutes_for_existing_users(scratch, record_property):
    record_property("wi", "add-author-muting#1.1")
    _upgrade(scratch, BEFORE_AUTHOR_MUTES)
    engine = create_engine(scratch)
    try:
        with engine.begin() as conn:
            muter_id, muted_id = (
                conn.execute(
                    text(
                        "INSERT INTO users (username, email, password_hash) "
                        "VALUES (:name, :email, 'x') RETURNING id"
                    ),
                    {"name": name, "email": f"{name}@jake.jake"},
                ).scalar_one()
                for name in ("muter", "muted")
            )

        _upgrade(scratch, "head")

        from conduit.models.author_mute import AuthorMute

        count = select(func.count()).select_from(AuthorMute)
        with Session(engine) as session:
            before = session.scalar(count)
            session.add(AuthorMute(muter_id=muter_id, muted_id=muted_id))
            session.commit()
            after = session.scalar(count)
    finally:
        engine.dispose()

    assert (before, after) == (0, 1)


def _users(session, count):
    """`count` kullanıcı ekler; id'lerini döner."""
    from conduit.models.user import User

    added = [
        User(username=f"author-mute-{n}", email=f"author-mute-{n}@jake.jake", password_hash="x") for n in range(count)
    ]
    session.add_all(added)
    session.commit()
    return [user.id for user in added]


def test_there_is_one_row_per_muter_and_author(session, record_property):
    record_property("wi", "add-author-muting#1.1")
    from conduit.models.author_mute import AuthorMute

    ali, veli, ayse = _users(session, 3)
    session.add_all(
        [
            AuthorMute(muter_id=ali, muted_id=veli),
            AuthorMute(muter_id=ali, muted_id=ayse),
            AuthorMute(muter_id=veli, muted_id=ali),
        ]
    )
    session.commit()
    session.expunge_all()

    session.add(AuthorMute(muter_id=ali, muted_id=veli))
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()

    assert session.scalar(select(func.count()).select_from(AuthorMute)) == 3


@pytest.mark.parametrize("deleted", [0, 1], ids=["muter", "muted"])
def test_database_removes_mute_when_either_user_is_deleted(session, record_property, deleted):
    record_property("wi", "add-author-muting#1.1")
    from conduit.models.author_mute import AuthorMute
    from conduit.models.user import User

    ali, veli, ayse, zeki = _users(session, 4)
    session.add_all([AuthorMute(muter_id=ali, muted_id=veli), AuthorMute(muter_id=ayse, muted_id=zeki)])
    session.commit()
    session.expunge_all()

    session.execute(delete(User).where(User.id == (ali, veli)[deleted]))
    session.commit()

    assert session.scalars(select(AuthorMute.muter_id)).all() == [ayse]


@pytest.mark.parametrize("deleted", ["ali", "veli"], ids=["muter", "muted"])
def test_account_deletion_removes_the_mute(client, session, record_property, deleted):
    record_property("wi", "add-author-muting#1.1")
    from conduit.models.author_mute import AuthorMute

    headers = {}
    for name in ("ali", "veli", "ayse", "zeki"):
        user = {"username": name, "email": f"{name}@jake.jake", "password": PASSWORD}
        response = client.post("/api/users", json={"user": user})
        assert response.status_code == 201
        headers[name] = {"Authorization": f"Token {response.json()['user']['token']}"}
    for muter, muted in (("ali", "veli"), ("ayse", "zeki")):
        assert client.post(f"/api/profiles/{muted}/mute", headers=headers[muter]).status_code == 200

    response = client.request("DELETE", "/api/user", headers=headers[deleted], json={"user": {"password": PASSWORD}})

    assert response.status_code == 204
    # `ali`–`veli` kaydı gider; `ayse`–`zeki` kaydı kalır.
    assert session.scalar(select(func.count()).select_from(AuthorMute)) == 1
