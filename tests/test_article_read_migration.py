"""Okuma kaydının (`ArticleRead` modeli) migration'ı, benzersizlik kısıtları ve silmeyle temizlenmesi."""
import os
import secrets
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import create_engine, func, make_url, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from conduit.core.config import database_url

ROOT = Path(__file__).resolve().parents[1]
# Okuma kaydından önceki son revision.
BEFORE_READS = "0015"


@pytest.fixture
def scratch() -> Iterator[str]:
    """Boş, geçici bir schema'ya bağlanan veritabanı adresi."""
    schema = f"article_read_migration_{secrets.token_hex(4)}"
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


def test_migration_adds_empty_reads_and_keeps_existing_articles(scratch, record_property):
    record_property("wi", "add-read-count#1.1")
    _upgrade(scratch, BEFORE_READS)
    engine = create_engine(scratch)
    try:
        with engine.begin() as conn:
            author_id = conn.execute(
                text(
                    "INSERT INTO users (username, email, password_hash) "
                    "VALUES ('migration', 'migration@jake.jake', 'x') RETURNING id"
                )
            ).scalar_one()
            article_id = conn.execute(
                text(
                    "INSERT INTO articles "
                    "(slug, title, description, body, tag_list, draft, author_id, created_at, updated_at) "
                    "VALUES ('old', 'old', 'd', 'b', '{}', false, :author_id, now(), now()) RETURNING id"
                ),
                {"author_id": author_id},
            ).scalar_one()

        _upgrade(scratch, "head")

        from conduit.models.read import ArticleRead

        with Session(engine) as session:
            assert session.scalar(select(func.count()).select_from(ArticleRead)) == 0
            session.add(ArticleRead(article_id=article_id, user_id=author_id))
            session.add(ArticleRead(article_id=article_id, reader_id="browser-1"))
            session.commit()
            assert session.scalar(select(func.count()).select_from(ArticleRead)) == 2
        with engine.connect() as conn:
            rows = conn.execute(text("SELECT slug, updated_at = created_at FROM articles")).all()
    finally:
        engine.dispose()

    assert [tuple(row) for row in rows] == [("old", True)]


@pytest.mark.parametrize("kind", ["user", "reader-id"])
def test_reader_has_only_one_record_per_article(session, record_property, kind):
    record_property("wi", "add-read-count#1.1")
    from conduit.models.article import Article
    from conduit.models.read import ArticleRead
    from conduit.models.user import User

    author, reader, other = (
        User(username=f"read-model-{n}", email=f"read-model-{n}@jake.jake", password_hash="x") for n in (1, 2, 3)
    )
    first, second = (
        Article(slug=f"read-model-{n}", title="t", description="d", body="b", tag_list=[], author=author)
        for n in (1, 2)
    )
    session.add_all([first, second, reader, other])
    session.commit()
    first_id, second_id = first.id, second.id
    if kind == "user":
        identity, another = {"user_id": reader.id}, {"user_id": other.id}
    else:
        identity, another = {"reader_id": "browser-1"}, {"reader_id": "browser-2"}

    # Aynı okuyucu başka makalede, başka okuyucu aynı makalede kaydedilebilir.
    session.add_all(
        [
            ArticleRead(article_id=first_id, **identity),
            ArticleRead(article_id=second_id, **identity),
            ArticleRead(article_id=first_id, **another),
        ]
    )
    session.commit()

    session.add(ArticleRead(article_id=first_id, **identity))
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()

    assert session.scalar(select(func.count()).select_from(ArticleRead)) == 3


def _register(client, username):
    user = {"username": username, "email": f"{username}@jake.jake", "password": "jakejake"}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


@pytest.mark.parametrize(("target", "remaining"), [("article", 0), ("reader", 1), ("author", 0)])
def test_deleting_article_or_account_removes_read_records(client, connection, record_property, target, remaining):
    record_property("wi", "add-read-count#1.1")
    from conduit.models.read import ArticleRead

    writer = _register(client, "writer")
    reader = _register(client, "reader")
    article = {"title": "okunan", "description": "d", "body": "b"}
    response = client.post("/api/articles", headers=writer, json={"article": article})
    assert response.status_code == 201
    slug = response.json()["article"]["slug"]
    assert client.post(f"/api/articles/{slug}/reads", headers=reader).status_code == 204
    assert client.post(f"/api/articles/{slug}/reads", json={"readerId": "browser-1"}).status_code == 204
    count = select(func.count()).select_from(ArticleRead)
    assert connection.execute(count).scalar_one() == 2

    if target == "article":
        assert client.delete(f"/api/articles/{slug}", headers=writer).status_code == 204
        # Bağlı kayıtlar ancak kalıcı silmede silinir.
        response = client.delete(f"/api/user/deleted-articles/{slug}", headers=writer)
    else:
        headers = reader if target == "reader" else writer
        response = client.request("DELETE", "/api/user", headers=headers, json={"user": {"password": "jakejake"}})

    assert response.status_code == 204
    assert connection.execute(count).scalar_one() == remaining
