"""Anket, seçenek ve oy tablolarının (`Poll`, `PollOption`, `PollVote` modelleri) migration'ı ve silmeyle temizlenmesi."""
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
# Anketlerden önceki son revision.
BEFORE_POLLS = "0034"


@pytest.fixture
def scratch() -> Iterator[str]:
    """Boş, geçici bir schema'ya bağlanan veritabanı adresi."""
    schema = f"poll_migration_{secrets.token_hex(4)}"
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


def test_migration_adds_empty_poll_tables_and_keeps_existing_articles(scratch, record_property):
    record_property("wi", "add-article-polls#1.1")
    _upgrade(scratch, BEFORE_POLLS)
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

        from conduit.models.poll import Poll, PollOption, PollVote

        with Session(engine) as session:
            for model in (Poll, PollOption, PollVote):
                assert session.scalar(select(func.count()).select_from(model)) == 0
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


def _poll(client, headers, slug, options=("Go", "Rust")):
    body = {"poll": {"question": "Hangisi?", "options": list(options)}}
    response = client.put(f"/api/articles/{slug}/poll", headers=headers, json=body)
    assert response.status_code == 200
    return [option["id"] for option in response.json()["poll"]["options"]]


def _vote(client, headers, slug, option_id):
    body = {"vote": {"optionId": option_id}}
    assert client.post(f"/api/articles/{slug}/poll/vote", headers=headers, json=body).status_code == 200


def _counts(connection):
    """Bütün anket, seçenek ve oy kayıtlarının sayıları."""
    from conduit.models.poll import Poll, PollOption, PollVote

    return tuple(
        connection.execute(select(func.count()).select_from(model)).scalar_one()
        for model in (Poll, PollOption, PollVote)
    )


def _world(client):
    """`author`ın ve `other`ın birer anketli yazısı; her ankete `reader` ve diğer yazar oy vermiştir."""
    headers = {name: _register(client, name) for name in ("author", "reader", "other")}
    slugs = {}
    for owner, voter in (("author", "other"), ("other", "author")):
        slugs[owner] = _article(client, headers[owner], f"{owner} yazısı")
        first, second = _poll(client, headers[owner], slugs[owner])
        _vote(client, headers["reader"], slugs[owner], first)
        _vote(client, headers[voter], slugs[owner], second)
    return headers, slugs


def test_database_removes_poll_and_votes_only_when_the_article_is_purged(client, connection, record_property):
    record_property("wi", "add-article-polls#1.1")
    headers, slugs = _world(client)
    assert _counts(connection) == (2, 4, 4)

    assert client.delete(f"/api/articles/{slugs['author']}", headers=headers["author"]).status_code == 204
    # Silinen yazının anketi geri getirilebilsin diye durur.
    assert _counts(connection) == (2, 4, 4)
    response = client.delete(f"/api/user/deleted-articles/{slugs['author']}", headers=headers["author"])

    assert response.status_code == 204
    assert _counts(connection) == (1, 2, 2)


@pytest.mark.parametrize(
    ("deleted", "expected"),
    # `reader`: anketler durur, iki oyu silinir; `author`: kendi anketi ve öteki ankete verdiği oy silinir.
    [("reader", (2, 4, 2)), ("author", (1, 2, 1))],
)
def test_deleting_account_removes_its_polls_and_votes(client, connection, record_property, deleted, expected):
    record_property("wi", "add-article-polls#1.1")
    headers, _ = _world(client)
    assert _counts(connection) == (2, 4, 4)

    response = client.request("DELETE", "/api/user", headers=headers[deleted], json={"user": {"password": "jakejake"}})

    assert response.status_code == 204
    assert _counts(connection) == expected


def test_option_ids_are_not_reused(client, record_property):
    record_property("wi", "add-article-polls#1.1")
    author = _register(client, "author")
    slug = _article(client, author, "yazı")

    first = _poll(client, author, slug)
    changed = _poll(client, author, slug, ("C", "D"))
    assert client.delete(f"/api/articles/{slug}/poll", headers=author).status_code == 204
    recreated = _poll(client, author, slug)

    ids = first + changed + recreated
    assert len(set(ids)) == len(ids)
