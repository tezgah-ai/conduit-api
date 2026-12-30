"""Yazı tepkisi tablosunun (`ArticleReaction` modeli) migration'ı, kısıtları ve silmeyle temizlenmesi."""
import os
import secrets
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import create_engine, delete, func, make_url, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

from conduit.core.config import database_url

ROOT = Path(__file__).resolve().parents[1]
# Yazı tepkilerinden önceki son revision.
BEFORE_REACTIONS = "0044"
PASSWORD = "jakejake"


@pytest.fixture
def scratch() -> Iterator[str]:
    """Boş, geçici bir schema'ya bağlanan veritabanı adresi."""
    schema = f"reaction_migration_{secrets.token_hex(4)}"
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


def test_migration_adds_empty_reaction_table_and_keeps_existing_articles(scratch, record_property):
    record_property("wi", "add-article-reactions#1.5")
    _upgrade(scratch, BEFORE_REACTIONS)
    engine = create_engine(scratch)
    try:
        with engine.begin() as conn:
            user_id = conn.execute(
                text(
                    "INSERT INTO users (username, email, password_hash) "
                    "VALUES ('migration', 'migration@jake.jake', 'x') RETURNING id"
                )
            ).scalar_one()
            article_id = conn.execute(
                text(
                    "INSERT INTO articles "
                    "(slug, title, description, body, tag_list, draft, author_id, created_at, updated_at) "
                    "VALUES ('old', 'old', 'd', 'b', '{}', false, :user_id, now(), now()) RETURNING id"
                ),
                {"user_id": user_id},
            ).scalar_one()

        _upgrade(scratch, "head")

        from conduit.models.article_reaction import ArticleReaction

        with Session(engine) as session:
            assert session.scalar(select(func.count()).select_from(ArticleReaction)) == 0
            session.add(ArticleReaction(user_id=user_id, article_id=article_id, type="funny"))
            session.commit()
            assert session.scalar(select(func.count()).select_from(ArticleReaction)) == 1
        with engine.connect() as conn:
            rows = conn.execute(text("SELECT slug, updated_at = created_at FROM articles")).all()
    finally:
        engine.dispose()

    assert [tuple(row) for row in rows] == [("old", True)]


def _models(session):
    """İki tepki veren ve bir yazarın iki makalesi; id'lerini döner."""
    from conduit.models.article import Article
    from conduit.models.user import User

    author, reader, other = (
        User(username=f"react-model-{n}", email=f"react-model-{n}@jake.jake", password_hash="x") for n in (1, 2, 3)
    )
    first, second = (
        Article(slug=f"react-model-{n}", title="t", description="d", body="b", tag_list=[], author=author)
        for n in (1, 2)
    )
    session.add_all([first, second, reader, other])
    session.commit()
    return reader.id, other.id, first.id, second.id


def test_user_has_only_one_reaction_per_article(session, record_property):
    record_property("wi", "add-article-reactions#1.1")
    from conduit.models.article_reaction import ArticleReaction

    reader_id, other_id, first_id, second_id = _models(session)
    session.add_all(
        [
            ArticleReaction(user_id=reader_id, article_id=first_id, type="funny"),
            ArticleReaction(user_id=reader_id, article_id=second_id, type="thought"),
            ArticleReaction(user_id=other_id, article_id=first_id, type="surprised"),
        ]
    )
    session.commit()
    session.expunge_all()

    # Tür farklı olsa da ikinci kayıt kabul edilmez.
    session.add(ArticleReaction(user_id=reader_id, article_id=first_id, type="moved"))
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()

    assert session.scalar(select(func.count()).select_from(ArticleReaction)) == 3


def test_database_rejects_unknown_reaction_type(session, record_property):
    record_property("wi", "add-article-reactions#1.1")
    from conduit.models.article_reaction import ArticleReaction

    reader_id, _, first_id, _ = _models(session)
    insert = text(
        f"INSERT INTO {ArticleReaction.__tablename__} (user_id, article_id, type) "
        "VALUES (:user_id, :article_id, 'like')"
    )

    with pytest.raises(DBAPIError):
        with session.begin_nested():
            session.execute(insert, {"user_id": reader_id, "article_id": first_id})

    assert session.scalar(select(func.count()).select_from(ArticleReaction)) == 0


@pytest.mark.parametrize("target", ["article", "user"])
def test_database_removes_reactions_with_their_article_or_user(session, record_property, target):
    record_property("wi", "add-article-reactions#1.1")
    from conduit.models.article import Article
    from conduit.models.article_reaction import ArticleReaction
    from conduit.models.user import User

    reader_id, _, first_id, _ = _models(session)
    session.add(ArticleReaction(user_id=reader_id, article_id=first_id, type="funny"))
    session.commit()
    session.expunge_all()

    model, row_id = (Article, first_id) if target == "article" else (User, reader_id)
    session.execute(delete(model).where(model.id == row_id))
    session.commit()

    assert session.scalar(select(func.count()).select_from(ArticleReaction)) == 0


def _register(client, username):
    user = {"username": username, "email": f"{username}@jake.jake", "password": PASSWORD}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _create(client, headers, title):
    article = {"title": title, "description": "d", "body": "b"}
    response = client.post("/api/articles", headers=headers, json={"article": article})
    assert response.status_code == 201
    return response.json()["article"]["slug"]


@pytest.mark.parametrize("target", ["article", "reader", "author"])
def test_permanent_deletion_of_article_or_account_removes_reaction_rows(client, connection, record_property, target):
    record_property("wi", "add-article-reactions#1.1")
    from conduit.models.article_reaction import ArticleReaction

    headers = {name: _register(client, name) for name in ("author", "reader", "other")}
    slug = _create(client, headers["author"], "silinecek")
    kept_slug = _create(client, headers["other"], "kalan")
    for name, article in (("reader", slug), ("other", slug), ("reader", kept_slug)):
        response = client.put(
            f"/api/articles/{article}/reactions", headers=headers[name], json={"reaction": {"type": "funny"}}
        )
        assert response.status_code == 200
    count = select(func.count()).select_from(ArticleReaction)
    assert connection.execute(count).scalar_one() == 3

    if target == "article":
        assert client.delete(f"/api/articles/{slug}", headers=headers["author"]).status_code == 204
        # Bağlı kayıtlar ancak kalıcı silmede silinir.
        response = client.delete(f"/api/user/deleted-articles/{slug}", headers=headers["author"])
    else:
        response = client.request("DELETE", "/api/user", headers=headers[target], json={"user": {"password": PASSWORD}})

    assert response.status_code == 204
    # `reader`: yalnızca `other`ın tepkisi; ötekiler: yalnızca kalan makaledeki tepki.
    assert connection.execute(count).scalar_one() == 1
