"""Sabit makale kaydının (`pins` tablosu, `Pin` modeli) migration'ı ve silmeyle temizlenmesi."""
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
# Sabit makale kaydından önceki son revision.
BEFORE_PINNING = "0013"


@pytest.fixture
def scratch() -> Iterator[str]:
    """Boş, geçici bir schema'ya bağlanan veritabanı adresi."""
    schema = f"article_pin_migration_{secrets.token_hex(4)}"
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


def test_migration_adds_empty_pins_and_keeps_existing_articles(scratch, record_property):
    record_property("wi", "add-article-pinning#1.1")
    _upgrade(scratch, BEFORE_PINNING)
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

        from conduit.models.pin import Pin

        with Session(engine) as session:
            assert session.scalar(select(func.count()).select_from(Pin)) == 0
            session.add(Pin(user_id=author_id, article_id=article_id))
            session.commit()
            assert session.scalar(select(func.count()).select_from(Pin)) == 1
        with engine.connect() as conn:
            rows = conn.execute(text("SELECT slug, updated_at = created_at FROM articles")).all()
    finally:
        engine.dispose()

    assert [tuple(row) for row in rows] == [("old", True)]


def test_user_can_have_only_one_pin(session, record_property):
    record_property("wi", "add-article-pinning#1.1")
    from conduit.models.article import Article
    from conduit.models.pin import Pin
    from conduit.models.user import User

    author = User(username="pin-model", email="pin-model@jake.jake", password_hash="x")
    first, second = (
        Article(slug=f"pin-model-{n}", title="t", description="d", body="b", tag_list=[], author=author)
        for n in (1, 2)
    )
    session.add_all([first, second])
    session.commit()
    author_id, first_id, second_id = author.id, first.id, second.id
    session.add(Pin(user_id=author_id, article_id=first_id))
    session.commit()
    session.expunge_all()

    session.add(Pin(user_id=author_id, article_id=second_id))
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()

    assert list(session.scalars(select(Pin.article_id).where(Pin.user_id == author_id))) == [first_id]


def _register(client, username):
    user = {"username": username, "email": f"{username}@jake.jake", "password": "jakejake"}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _create_and_pin(client, headers):
    article = {"title": "sabit", "description": "d", "body": "b"}
    response = client.post("/api/articles", headers=headers, json={"article": article})
    assert response.status_code == 201
    slug = response.json()["article"]["slug"]
    assert client.post(f"/api/articles/{slug}/pin", headers=headers).status_code == 200
    return slug


@pytest.mark.parametrize("target", ["article", "account"])
def test_deleting_article_or_account_removes_pin_record(client, connection, record_property, target):
    record_property("wi", "add-article-pinning#1.1")
    from conduit.models.pin import Pin

    headers = _register(client, "writer")
    slug = _create_and_pin(client, headers)
    count = select(func.count()).select_from(Pin)
    assert connection.execute(count).scalar_one() == 1

    if target == "article":
        assert client.delete(f"/api/articles/{slug}", headers=headers).status_code == 204
        # Bağlı kayıt ancak kalıcı silmede silinir.
        response = client.delete(f"/api/user/deleted-articles/{slug}", headers=headers)
    else:
        response = client.request("DELETE", "/api/user", headers=headers, json={"user": {"password": "jakejake"}})

    assert response.status_code == 204
    assert connection.execute(count).scalar_one() == 0
