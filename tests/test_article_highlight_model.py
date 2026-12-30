"""Saklanan cümle tablosunun (`ArticleHighlight` modeli) migration'ı ve silmeyle temizlenmesi."""
import os
import secrets
import subprocess
import sys
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine, delete, func, make_url, select, text, update
from sqlalchemy.orm import Session

from conduit.core.config import database_url

ROOT = Path(__file__).resolve().parents[1]
# Saklanan cümlelerden önceki son revision.
BEFORE_ARTICLE_HIGHLIGHTS = "0038"


@pytest.fixture
def scratch() -> Iterator[str]:
    """Boş, geçici bir schema'ya bağlanan veritabanı adresi."""
    schema = f"article_highlight_migration_{secrets.token_hex(4)}"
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


def test_migration_adds_empty_highlights_and_keeps_existing_articles(scratch, record_property):
    record_property("wi", "add-article-highlights#1.1")
    _upgrade(scratch, BEFORE_ARTICLE_HIGHLIGHTS)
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

        from conduit.models.article_highlight import ArticleHighlight

        with Session(engine) as session:
            assert session.scalar(select(func.count()).select_from(ArticleHighlight)) == 0
            highlight = ArticleHighlight(user_id=author_id, article_id=article_id, text="cümle", occurrence=2)
            session.add(highlight)
            session.commit()
            assert (highlight.text, highlight.occurrence) == ("cümle", 2)
            assert highlight.id is not None
            # Saklanma zamanı verilmeden kaydedilince dolar.
            assert highlight.created_at is not None
        with engine.connect() as conn:
            slugs = conn.execute(text("SELECT slug FROM articles")).scalars().all()
    finally:
        engine.dispose()

    assert slugs == ["old"]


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
    """Üç kayıt: `reader` ve `other`ın silinecek makalede, `reader`ın kalan makalede cümlesi vardır."""
    headers = {name: _register(client, name) for name in ("author", "reader", "other")}
    slug = _create(client, headers["author"], "silinecek")
    kept = _create(client, headers["other"], "kalan")
    for name, target in (("reader", slug), ("other", slug), ("reader", kept)):
        body = {"highlight": {"text": "cümle", "occurrence": 0}}
        response = client.post(f"/api/articles/{target}/highlights", headers=headers[name], json=body)
        assert response.status_code == 201
    return headers, slug


def _rows(connection):
    from conduit.models.article_highlight import ArticleHighlight

    return connection.execute(select(func.count()).select_from(ArticleHighlight)).scalar_one()


@pytest.mark.parametrize("target", ["article", "user"])
def test_database_removes_highlight_with_its_article_or_user(client, session, connection, record_property, target):
    record_property("wi", "add-article-highlights#1.1")
    from conduit.models.article import Article
    from conduit.models.article_highlight import ArticleHighlight
    from conduit.models.user import User

    _register(client, "author")
    _register(client, "reader")
    author_id = session.scalars(select(User.id).where(User.username == "author")).one()
    reader_id = session.scalars(select(User.id).where(User.username == "reader")).one()
    article = Article(slug="highlight-model", title="t", description="d", body="b", tag_list=[], author_id=author_id)
    session.add(article)
    session.commit()
    article_id = article.id
    session.add(ArticleHighlight(user_id=reader_id, article_id=article_id, text="cümle", occurrence=0))
    session.commit()
    session.expunge_all()
    assert _rows(connection) == 1

    model, row_id = (Article, article_id) if target == "article" else (User, reader_id)
    session.execute(delete(model).where(model.id == row_id))
    session.commit()

    assert _rows(connection) == 0


@pytest.mark.parametrize("target", ["article", "reader", "author"])
def test_deleting_article_or_account_removes_highlight_rows(client, connection, record_property, target):
    record_property("wi", "add-article-highlights#1.1")
    headers, slug = _world(client)
    assert _rows(connection) == 3

    if target == "article":
        assert client.delete(f"/api/articles/{slug}", headers=headers["author"]).status_code == 204
        # Geri getirilebilir silmede kayıtlar durur; yalnızca kalıcı silme siler.
        assert _rows(connection) == 3
        response = client.delete(f"/api/user/deleted-articles/{slug}", headers=headers["author"])
    else:
        response = client.request(
            "DELETE", "/api/user", headers=headers[target], json={"user": {"password": "jakejake"}}
        )

    assert response.status_code == 204
    # `article` ve `author`: yalnızca kalan makalenin kaydı; `reader`: yalnızca `other`ın kaydı.
    assert _rows(connection) == 1


def test_expired_deleted_article_loses_its_highlights(client, session, connection, record_property):
    record_property("wi", "add-article-highlights#1.1")
    from conduit.models.article import KEPT_FOR, Article

    headers, slug = _world(client)
    assert client.delete(f"/api/articles/{slug}", headers=headers["author"]).status_code == 204
    expired = datetime.now(UTC) - KEPT_FOR - timedelta(minutes=1)
    session.execute(update(Article).where(Article.slug == slug).values(deleted_at=expired))
    session.commit()

    # Süresi dolan makale, makaleleri okuyan ilk istekte kalıcı silinir.
    assert client.get("/api/articles").status_code == 200

    assert _rows(connection) == 1
