"""Etiket takibi tablosunun (`TagFollow` modeli) migration'ı, benzersizliği ve hesapla birlikte silinmesi."""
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
# Etiket takibinden önceki son revision.
BEFORE_TAG_FOLLOWS = "0026"
PASSWORD = "jakejake"


@pytest.fixture
def scratch() -> Iterator[str]:
    """Boş, geçici bir schema'ya bağlanan veritabanı adresi."""
    schema = f"tag_follow_migration_{secrets.token_hex(4)}"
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


def test_migration_adds_empty_tag_follows_for_existing_users(scratch, record_property):
    record_property("wi", "add-tag-following#1.1")
    _upgrade(scratch, BEFORE_TAG_FOLLOWS)
    engine = create_engine(scratch)
    try:
        with engine.begin() as conn:
            follower_id = conn.execute(
                text(
                    "INSERT INTO users (username, email, password_hash) "
                    "VALUES ('follower', 'follower@jake.jake', 'x') RETURNING id"
                )
            ).scalar_one()

        _upgrade(scratch, "head")

        from conduit.models.tag_follow import TagFollow

        count = select(func.count()).select_from(TagFollow)
        with Session(engine) as session:
            before = session.scalar(count)
            session.add(TagFollow(follower_id=follower_id, tag="go"))
            session.commit()
            after = session.scalar(count)
    finally:
        engine.dispose()

    assert (before, after) == (0, 1)


def _users(session):
    """İki kullanıcı ekler; id'lerini döner."""
    from conduit.models.user import User

    added = [User(username=f"tag-model-{n}", email=f"tag-model-{n}@jake.jake", password_hash="x") for n in (1, 2)]
    session.add_all(added)
    session.commit()
    return [user.id for user in added]


def test_follower_has_one_row_per_tag(session, record_property):
    record_property("wi", "add-tag-following#1.1")
    from conduit.models.tag_follow import TagFollow

    follower, other = _users(session)
    session.add_all(
        [
            TagFollow(follower_id=follower, tag="go"),
            TagFollow(follower_id=follower, tag="Go"),
            TagFollow(follower_id=follower, tag="rust"),
            TagFollow(follower_id=other, tag="go"),
        ]
    )
    session.commit()
    session.expunge_all()

    session.add(TagFollow(follower_id=follower, tag="go"))
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()

    assert session.scalar(select(func.count()).select_from(TagFollow)) == 4


def test_database_removes_row_with_follower(session, record_property):
    record_property("wi", "add-tag-following#1.1")
    from conduit.models.tag_follow import TagFollow
    from conduit.models.user import User

    follower, other = _users(session)
    session.add_all([TagFollow(follower_id=follower, tag="go"), TagFollow(follower_id=other, tag="go")])
    session.commit()
    session.expunge_all()

    session.execute(delete(User).where(User.id == follower))
    session.commit()

    assert session.scalars(select(TagFollow.follower_id)).all() == [other]


def test_account_deletion_removes_only_own_tag_follows(client, session, record_property):
    record_property("wi", "add-tag-following#1.1")
    from conduit.models.tag_follow import TagFollow

    headers = {}
    for name in ("ali", "veli"):
        user = {"username": name, "email": f"{name}@jake.jake", "password": PASSWORD}
        response = client.post("/api/users", json={"user": user})
        assert response.status_code == 201
        headers[name] = {"Authorization": f"Token {response.json()['user']['token']}"}
    for name, tag in (("ali", "go"), ("ali", "rust"), ("veli", "go")):
        assert client.post(f"/api/tags/{tag}/follow", headers=headers[name]).status_code == 200

    response = client.request("DELETE", "/api/user", headers=headers["ali"], json={"user": {"password": PASSWORD}})

    assert response.status_code == 204
    assert session.scalar(select(func.count()).select_from(TagFollow)) == 1
    assert client.get("/api/tags/followed", headers=headers["veli"]).json() == {"tags": ["go"]}
