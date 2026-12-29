"""Not tablosunun (`ArticleNote` modeli) migration'ı, benzersizliği ve silmeyle temizlenmesi."""
import os
import secrets
import subprocess
import sys
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine, delete, func, make_url, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from conduit.core.config import database_url

ROOT = Path(__file__).resolve().parents[1]
# Notlardan önceki son revision.
BEFORE_ARTICLE_NOTES = "0034"


@pytest.fixture
def scratch() -> Iterator[str]:
    """Boş, geçici bir schema'ya bağlanan veritabanı adresi."""
    schema = f"article_note_migration_{secrets.token_hex(4)}"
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


def test_migration_adds_empty_article_notes_and_keeps_existing_articles(scratch, record_property):
    record_property("wi", "add-article-notes#1.1")
    _upgrade(scratch, BEFORE_ARTICLE_NOTES)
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

        from conduit.models.article_note import ArticleNote

        with Session(engine) as session:
            assert session.scalar(select(func.count()).select_from(ArticleNote)) == 0
            session.add(ArticleNote(user_id=author_id, article_id=article_id, body="not"))
            session.commit()
            assert session.scalar(select(ArticleNote.body)) == "not"
        with engine.connect() as conn:
            rows = conn.execute(text("SELECT slug, updated_at = created_at FROM articles")).all()
    finally:
        engine.dispose()

    assert [tuple(row) for row in rows] == [("old", True)]


def _models(session):
    """İki okuyucu ve yazarı ayrı bir kullanıcı olan iki makale; id'lerini döner."""
    from conduit.models.article import Article
    from conduit.models.user import User

    author, reader, other = (
        User(username=f"note-model-{n}", email=f"note-model-{n}@jake.jake", password_hash="x") for n in (1, 2, 3)
    )
    first, second = (
        Article(slug=f"note-model-{n}", title="t", description="d", body="b", tag_list=[], author=author)
        for n in (1, 2)
    )
    session.add_all([first, second, reader, other])
    session.commit()
    return reader.id, other.id, first.id, second.id


def test_user_has_only_one_note_per_article(session, record_property):
    record_property("wi", "add-article-notes#1.1")
    from conduit.models.article_note import ArticleNote

    reader_id, other_id, first_id, second_id = _models(session)
    session.add_all(
        [
            ArticleNote(user_id=reader_id, article_id=first_id, body="bir"),
            ArticleNote(user_id=reader_id, article_id=second_id, body="iki"),
            ArticleNote(user_id=other_id, article_id=first_id, body="üç"),
        ]
    )
    session.commit()
    session.expunge_all()

    session.add(ArticleNote(user_id=reader_id, article_id=first_id, body="dört"))
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()

    assert session.scalar(select(func.count()).select_from(ArticleNote)) == 3


@pytest.mark.parametrize("target", ["article", "user"])
def test_database_removes_note_with_its_article_or_user(session, record_property, target):
    record_property("wi", "add-article-notes#1.1")
    from conduit.models.article import Article
    from conduit.models.article_note import ArticleNote
    from conduit.models.user import User

    reader_id, _, first_id, _ = _models(session)
    session.add(ArticleNote(user_id=reader_id, article_id=first_id, body="not"))
    session.commit()
    session.expunge_all()

    model, row_id = (Article, first_id) if target == "article" else (User, reader_id)
    session.execute(delete(model).where(model.id == row_id))
    session.commit()

    assert session.scalar(select(func.count()).select_from(ArticleNote)) == 0


def _register(client, username):
    user = {"username": username, "email": f"{username}@jake.jake", "password": "jakejake"}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _create(client, headers, title):
    article = {"title": title, "description": "d", "body": "b"}
    response = client.post("/api/articles", headers=headers, json={"article": article})
    assert response.status_code == 201
    return response.json()["article"]["slug"]


def _world(client):
    """Üç not: `reader` ve `other`ın silinecek makalede, `reader`ın kalan makalede notu vardır."""
    headers = {name: _register(client, name) for name in ("author", "reader", "other")}
    slug = _create(client, headers["author"], "silinecek")
    kept = _create(client, headers["other"], "kalan")
    for name, noted in (("reader", slug), ("other", slug), ("reader", kept)):
        response = client.put(f"/api/articles/{noted}/note", headers=headers[name], json={"note": {"body": "not"}})
        assert response.status_code == 200
    return headers, slug


def _rows(connection):
    from conduit.models.article_note import ArticleNote

    return connection.execute(select(func.count()).select_from(ArticleNote)).scalar_one()


@pytest.mark.parametrize("target", ["article", "reader", "author"])
def test_deleting_article_or_account_removes_note_rows(client, connection, record_property, target):
    record_property("wi", "add-article-notes#1.5")
    headers, slug = _world(client)
    assert _rows(connection) == 3

    if target == "article":
        assert client.delete(f"/api/articles/{slug}", headers=headers["author"]).status_code == 204
        # Geri getirilebilir silmede notlar durur; yalnızca kalıcı silme siler.
        assert _rows(connection) == 3
        response = client.delete(f"/api/user/deleted-articles/{slug}", headers=headers["author"])
    else:
        response = client.request(
            "DELETE", "/api/user", headers=headers[target], json={"user": {"password": "jakejake"}}
        )

    assert response.status_code == 204
    # `article` ve `author`: yalnızca kalan makalenin notu; `reader`: yalnızca `other`ın notu.
    assert _rows(connection) == 1


def test_expired_deleted_article_loses_its_notes(client, session, connection, record_property):
    record_property("wi", "add-article-notes#1.5")
    from conduit.models.article import KEPT_FOR, Article

    headers, slug = _world(client)
    assert client.delete(f"/api/articles/{slug}", headers=headers["author"]).status_code == 204
    expired = datetime.now(UTC) - KEPT_FOR - timedelta(minutes=1)
    session.execute(update(Article).where(Article.slug == slug).values(deleted_at=expired))
    session.commit()

    # Süresi dolan makale, makaleleri okuyan ilk istekte kalıcı silinir.
    assert client.get("/api/articles").status_code == 200

    assert _rows(connection) == 1
