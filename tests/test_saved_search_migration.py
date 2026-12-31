"""Kayıtlı arama tablosunun (`SavedSearch` modeli) migration'ı, ad tekliği ve hesapla birlikte silinmesi."""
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
# Kayıtlı aramalardan önceki son revision.
BEFORE_SAVED_SEARCHES = "0049"
PASSWORD = "jakejake"


@pytest.fixture
def scratch() -> Iterator[str]:
    """Boş, geçici bir schema'ya bağlanan veritabanı adresi."""
    schema = f"saved_search_migration_{secrets.token_hex(4)}"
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


def _search(user_id, name_key, **fields):
    from conduit.models.saved_search import SavedSearch

    values = {"name": name_key, "q": "golang", "period": None, "sort": None, **fields}
    return SavedSearch(user_id=user_id, name_key=name_key, **values)


def test_migration_adds_empty_saved_searches_for_existing_users(scratch, record_property):
    record_property("wi", "add-saved-searches#1.1")
    _upgrade(scratch, BEFORE_SAVED_SEARCHES)
    engine = create_engine(scratch)
    try:
        with engine.begin() as conn:
            user_id = conn.execute(
                text(
                    "INSERT INTO users (username, email, password_hash) "
                    "VALUES ('searcher', 'searcher@jake.jake', 'x') RETURNING id"
                )
            ).scalar_one()

        _upgrade(scratch, "head")

        from conduit.models.saved_search import SavedSearch

        count = select(func.count()).select_from(SavedSearch)
        with Session(engine) as session:
            before = session.scalar(count)
            session.add(_search(user_id, "go", period="week", sort="favorites"))
            session.commit()
            after = session.scalar(count)
    finally:
        engine.dispose()

    assert (before, after) == (0, 1)


def _users(session):
    """İki kullanıcı ekler; id'lerini döner."""
    from conduit.models.user import User

    added = [User(username=f"search-model-{n}", email=f"search-model-{n}@jake.jake", password_hash="x") for n in (1, 2)]
    session.add_all(added)
    session.commit()
    return [user.id for user in added]


def test_user_has_one_saved_search_per_name_key(session, record_property):
    record_property("wi", "add-saved-searches#1.1")
    from conduit.models.saved_search import SavedSearch

    user, other = _users(session)
    session.add_all([_search(user, "iş"), _search(user, "tatil"), _search(other, "iş")])
    session.commit()
    session.expunge_all()

    session.add(_search(user, "iş", name="İş", q="rust"))
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()

    assert session.scalar(select(func.count()).select_from(SavedSearch)) == 3


def test_database_removes_saved_searches_with_user(session, record_property):
    record_property("wi", "add-saved-searches#1.1")
    from conduit.models.saved_search import SavedSearch
    from conduit.models.user import User

    user, other = _users(session)
    session.add_all([_search(user, "go"), _search(other, "go")])
    session.commit()
    session.expunge_all()

    session.execute(delete(User).where(User.id == user))
    session.commit()

    assert session.scalars(select(SavedSearch.user_id)).all() == [other]


def test_account_deletion_removes_only_own_saved_searches(client, session, record_property):
    record_property("wi", "add-saved-searches#1.5")
    from conduit.models.saved_search import SavedSearch

    headers = {}
    for username in ("ali", "veli"):
        user = {"username": username, "email": f"{username}@jake.jake", "password": PASSWORD}
        response = client.post("/api/users", json={"user": user})
        assert response.status_code == 201
        headers[username] = {"Authorization": f"Token {response.json()['user']['token']}"}
    for username, name in (("ali", "Go"), ("ali", "Rust"), ("veli", "Go")):
        body = {"savedSearch": {"name": name, "q": "golang"}}
        assert client.post("/api/user/saved-searches", headers=headers[username], json=body).status_code == 201

    response = client.request("DELETE", "/api/user", headers=headers["ali"], json={"user": {"password": PASSWORD}})

    assert response.status_code == 204
    assert session.scalar(select(func.count()).select_from(SavedSearch)) == 1
    remaining = client.get("/api/user/saved-searches", headers=headers["veli"]).json()["savedSearches"]
    assert [item["name"] for item in remaining] == ["Go"]
