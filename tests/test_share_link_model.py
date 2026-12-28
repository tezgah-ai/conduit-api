"""Paylaşım linki tablosunun (`ShareLink` modeli) migration'ı, benzersizliği ve makaleyle silinmesi."""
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
from conduit.models.article import Article
from conduit.models.user import User

ROOT = Path(__file__).resolve().parents[1]
# Paylaşım linkinden önceki son revision.
BEFORE_SHARE_LINKS = "0026"


@pytest.fixture
def scratch() -> Iterator[str]:
    """Boş, geçici bir schema'ya bağlanan veritabanı adresi."""
    schema = f"share_link_migration_{secrets.token_hex(4)}"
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


def test_migration_adds_empty_share_links_for_existing_articles(scratch, record_property):
    record_property("wi", "add-draft-share-link#1.1")
    _upgrade(scratch, BEFORE_SHARE_LINKS)
    engine = create_engine(scratch)
    try:
        with engine.begin() as conn:
            author_id = conn.execute(
                text(
                    "INSERT INTO users (username, email, password_hash) "
                    "VALUES ('author', 'author@jake.jake', 'x') RETURNING id"
                )
            ).scalar_one()
            article_id = conn.execute(
                text(
                    "INSERT INTO articles (slug, title, description, body, tag_list, author_id, "
                    "created_at, updated_at) "
                    "VALUES ('a', 'a', 'd', 'b', '{}', :author_id, now(), now()) RETURNING id"
                ),
                {"author_id": author_id},
            ).scalar_one()

        _upgrade(scratch, "head")

        from conduit.models.share_link import ShareLink

        count = select(func.count()).select_from(ShareLink)
        with Session(engine) as session:
            before = session.scalar(count)
            session.add(ShareLink(article_id=article_id, token="t" * 22))
            session.commit()
            after = session.scalar(count)
    finally:
        engine.dispose()

    assert (before, after) == (0, 1)


def _drafts(session):
    """Bir yazar ve iki taslağı; makalelerin id'lerini döner."""
    author = User(username="share-model", email="share-model@jake.jake", password_hash="x")
    drafts = [
        Article(slug=f"share-model-{n}", title="t", description="d", body="b", tag_list=[], draft=True, author=author)
        for n in (1, 2)
    ]
    session.add_all(drafts)
    session.commit()
    return [draft.id for draft in drafts]


def _count(session):
    from conduit.models.share_link import ShareLink

    return session.scalar(select(func.count()).select_from(ShareLink))


@pytest.mark.parametrize("duplicate", ["article", "token"])
def test_article_has_one_link_and_token_is_unique(session, record_property, duplicate):
    record_property("wi", "add-draft-share-link#1.1")
    from conduit.models.share_link import ShareLink

    first, second = _drafts(session)
    session.add(ShareLink(article_id=first, token="a" * 22))
    session.commit()
    session.expunge_all()

    if duplicate == "article":
        session.add(ShareLink(article_id=first, token="b" * 22))
    else:
        session.add(ShareLink(article_id=second, token="a" * 22))
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()

    assert _count(session) == 1


def test_database_removes_link_with_its_article(session, record_property):
    record_property("wi", "add-draft-share-link#1.1")
    from conduit.models.share_link import ShareLink

    first, second = _drafts(session)
    session.add_all([ShareLink(article_id=first, token="a" * 22), ShareLink(article_id=second, token="b" * 22)])
    session.commit()
    session.expunge_all()

    session.execute(delete(Article).where(Article.id == first))
    session.commit()

    assert _count(session) == 1


@pytest.mark.parametrize("how", ["purge", "account"])
def test_link_row_is_removed_when_article_is_permanently_deleted(client, session, record_property, how):
    record_property("wi", "add-draft-share-link#1.1")
    user = {"username": "ali", "email": "ali@jake.jake", "password": "jakejake"}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    headers = {"Authorization": f"Token {response.json()['user']['token']}"}
    article = {"title": "Gidecek", "description": "d", "body": "b", "draft": True}
    response = client.post("/api/articles", headers=headers, json={"article": article})
    assert response.status_code == 201
    slug = response.json()["article"]["slug"]
    assert client.post(f"/api/articles/{slug}/share-link", headers=headers).status_code == 200
    assert _count(session) == 1

    if how == "purge":
        assert client.delete(f"/api/articles/{slug}", headers=headers).status_code == 204
        assert client.delete(f"/api/user/deleted-articles/{slug}", headers=headers).status_code == 204
    else:
        body = {"user": {"password": "jakejake"}}
        assert client.request("DELETE", "/api/user", headers=headers, json=body).status_code == 204

    assert _count(session) == 0
