"""Okuma listelerinin (`ReadingList`, `ReadingListItem` modelleri) migration'ı ve silmeyle temizlenmesi."""
import os
import secrets
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import create_engine, func, make_url, select, text
from sqlalchemy.orm import Session

from conduit.core.config import database_url

ROOT = Path(__file__).resolve().parents[1]
# Okuma listelerinden önceki son revision.
BEFORE_READING_LISTS = "0030"


@pytest.fixture
def scratch() -> Iterator[str]:
    """Boş, geçici bir schema'ya bağlanan veritabanı adresi."""
    schema = f"reading_list_migration_{secrets.token_hex(4)}"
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


def test_migration_adds_empty_reading_lists_and_keeps_existing_articles(scratch, record_property):
    record_property("wi", "add-reading-lists#1.1")
    _upgrade(scratch, BEFORE_READING_LISTS)
    engine = create_engine(scratch)
    try:
        with engine.begin() as conn:
            author_id = conn.execute(
                text(
                    "INSERT INTO users (username, email, password_hash) "
                    "VALUES ('migration', 'migration@jake.jake', 'x') RETURNING id"
                )
            ).scalar_one()
            conn.execute(
                text(
                    "INSERT INTO articles "
                    "(slug, title, description, body, tag_list, draft, author_id, created_at, updated_at) "
                    "VALUES ('old', 'old', 'd', 'b', '{}', false, :author_id, now(), now())"
                ),
                {"author_id": author_id},
            )

        _upgrade(scratch, "head")

        from conduit.models.reading_list import ReadingList, ReadingListItem

        with Session(engine) as session:
            assert session.scalar(select(func.count()).select_from(ReadingList)) == 0
            assert session.scalar(select(func.count()).select_from(ReadingListItem)) == 0
        with engine.connect() as conn:
            rows = conn.execute(text("SELECT slug, updated_at = created_at FROM articles")).all()
    finally:
        engine.dispose()

    assert [tuple(row) for row in rows] == [("old", True)]


def _register(client, username):
    user = {"username": username, "email": f"{username}@jake.jake", "password": "jakejake"}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _article(client, headers, title):
    article = {"title": title, "description": "d", "body": "b"}
    response = client.post("/api/articles", headers=headers, json={"article": article})
    assert response.status_code == 201
    return response.json()["article"]["slug"]


def _list(client, headers, name, *slugs):
    response = client.post("/api/user/lists", headers=headers, json={"list": {"name": name}})
    assert response.status_code == 201
    list_id = response.json()["list"]["id"]
    for slug in slugs:
        assert client.post(f"/api/user/lists/{list_id}/articles/{slug}", headers=headers).status_code == 200
    return list_id


def _counts(connection):
    """Bütün liste ve liste-yazı kayıtlarının sayıları."""
    from conduit.models.reading_list import ReadingList, ReadingListItem

    return tuple(
        connection.execute(select(func.count()).select_from(model)).scalar_one()
        for model in (ReadingList, ReadingListItem)
    )


def _world(client):
    """`reader`ın iki, `other`ın bir listesi; `silinecek` yazısı `author`ın, `kalan` yazısı `other`ındır."""
    headers = {name: _register(client, name) for name in ("author", "reader", "other")}
    slug = _article(client, headers["author"], "silinecek")
    kept = _article(client, headers["other"], "kalan")
    _list(client, headers["reader"], "Tatil", slug, kept)
    _list(client, headers["reader"], "İş", slug)
    _list(client, headers["other"], "Tatil", slug)
    return headers, slug


def test_database_removes_items_but_not_lists_with_a_purged_article(client, connection, record_property):
    record_property("wi", "add-reading-lists#1.1")
    headers, slug = _world(client)
    assert _counts(connection) == (3, 4)

    assert client.delete(f"/api/articles/{slug}", headers=headers["author"]).status_code == 204
    # Silinen yazının kayıtları geri getirilebilsin diye durur.
    assert _counts(connection) == (3, 4)
    response = client.delete(f"/api/user/deleted-articles/{slug}", headers=headers["author"])

    assert response.status_code == 204
    assert _counts(connection) == (3, 1)


@pytest.mark.parametrize(
    ("deleted", "expected"),
    # `reader`: yalnızca `other`ın listesi ve kaydı; `author`: listeler durur, yalnızca `kalan` kaydı.
    [("reader", (1, 1)), ("author", (3, 1))],
)
def test_deleting_account_removes_its_lists_and_the_items_of_its_articles(
    client, connection, record_property, deleted, expected
):
    record_property("wi", "add-reading-lists#1.5")
    headers, _ = _world(client)
    assert _counts(connection) == (3, 4)

    response = client.request("DELETE", "/api/user", headers=headers[deleted], json={"user": {"password": "jakejake"}})

    assert response.status_code == 204
    assert _counts(connection) == expected
