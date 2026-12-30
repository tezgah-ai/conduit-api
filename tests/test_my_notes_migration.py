"""`article_notes.updated_at` alanının migration'ı ve migration'dan önce yazılmış notlar."""
import os
import secrets
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, make_url, text
from sqlalchemy.orm import Session

from conduit.core.config import database_url
from conduit.core.database import get_session
from conduit.core.security import hash_password
from conduit.main import app

ROOT = Path(__file__).resolve().parents[1]
# Notun kayıt zamanından önceki son revision.
BEFORE_NOTE_TIME = "0035"


@pytest.fixture
def scratch() -> Iterator[str]:
    """Boş, geçici bir schema'ya bağlanan veritabanı adresi."""
    schema = f"my_notes_migration_{secrets.token_hex(4)}"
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


@pytest.fixture
def engine(scratch) -> Iterator[Engine]:
    """Geçici schema'ya bağlanan engine; uygulamanın request'leri de onu kullanır."""
    scratch_engine = create_engine(scratch)

    def override() -> Iterator[Session]:
        with Session(scratch_engine) as session:
            yield session

    app.dependency_overrides[get_session] = override
    try:
        yield scratch_engine
    finally:
        app.dependency_overrides.clear()
        scratch_engine.dispose()


def _add_user(engine: Engine, username: str) -> None:
    """Kullanıcıyı eski schema'nın kolonlarıyla yazar; güncel uygulama sonradan eklenen kolonları da bekler."""
    with engine.begin() as conn:
        conn.execute(
            text("INSERT INTO users (username, email, password_hash) VALUES (:username, :email, :password_hash)"),
            {"username": username, "email": f"{username}@jake.jake", "password_hash": hash_password("jakejake")},
        )


def _login(client, username):
    """Güncel schema'da giriş yapar ve `Authorization` header'ını döner."""
    user = {"email": f"{username}@jake.jake", "password": "jakejake"}
    response = client.post("/api/users/login", json={"user": user})
    assert response.status_code == 200
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _create(engine: Engine, username: str, title: str) -> str:
    """Makaleyi eski schema'nın kolonlarıyla yazar; güncel uygulama sonradan eklenen kolonları da bekler."""
    with engine.begin() as conn:
        article_id = conn.execute(
            text(
                "INSERT INTO articles "
                "(slug, title, description, body, tag_list, draft, author_id, created_at, updated_at) "
                "SELECT :title, :title, 'd', 'b', '{}', false, users.id, now(), now() FROM users "
                "WHERE users.username = :username RETURNING id"
            ),
            {"username": username, "title": title},
        ).scalar_one()
        conn.execute(
            text("INSERT INTO article_slugs (slug, article_id) VALUES (:slug, :article_id)"),
            {"slug": title, "article_id": article_id},
        )
    return title


def _old_note(engine: Engine, username: str, slug: str, body: str) -> None:
    """Zaman alanı olmayan tabloya not yazar."""
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO article_notes (user_id, article_id, body) "
                "SELECT users.id, articles.id, :body FROM users, articles "
                "WHERE users.username = :username AND articles.slug = :slug"
            ),
            {"username": username, "slug": slug, "body": body},
        )


def _db_now(engine: Engine):
    with engine.connect() as conn:
        return conn.execute(text("SELECT clock_timestamp()")).scalar_one()


def test_migration_adds_required_time_with_zone_and_fills_existing_notes(scratch, engine, record_property):
    record_property("wi", "add-my-notes-page#1.1")
    _upgrade(scratch, BEFORE_NOTE_TIME)
    _add_user(engine, "writer")
    _add_user(engine, "reader")
    first, second = _create(engine, "writer", "ilk"), _create(engine, "writer", "ikinci")
    _old_note(engine, "reader", first, "eski not")

    before = _db_now(engine)
    _upgrade(scratch, "head")
    after = _db_now(engine)
    # Zaman verilmeden yazılan satır veritabanı varsayılanını alır.
    _old_note(engine, "reader", second, "sonraki not")

    with engine.connect() as conn:
        column = conn.execute(
            text(
                "SELECT data_type, is_nullable FROM information_schema.columns "
                "WHERE table_schema = current_schema() AND table_name = 'article_notes' "
                "AND column_name = 'updated_at'"
            )
        ).one_or_none()
        assert column is not None
        assert tuple(column) == ("timestamp with time zone", "NO")
        rows = dict(conn.execute(text("SELECT body, updated_at FROM article_notes")).all())

    assert before <= rows["eski not"] <= after
    assert rows["sonraki not"] >= after


def test_note_written_before_migration_stays_below_a_later_save(scratch, engine, record_property):
    record_property("wi", "add-my-notes-page#1.6")
    _upgrade(scratch, BEFORE_NOTE_TIME)
    _add_user(engine, "writer")
    _add_user(engine, "reader")
    # Eski not büyük `id`'li yazıdadır: eşit zamanlarda üstte kalırdı.
    new, old = _create(engine, "writer", "yeni"), _create(engine, "writer", "eski")
    _old_note(engine, "reader", old, "eski not")

    _upgrade(scratch, "head")
    client = TestClient(app)
    reader = _login(client, "reader")
    response = client.put(f"/api/articles/{new}/note", headers=reader, json={"note": {"body": "yeni not"}})
    assert response.status_code == 200

    response = client.get("/api/user/notes", headers=reader)

    assert response.status_code == 200
    assert [note["body"] for note in response.json()["notes"]] == ["yeni not", "eski not"]
    assert response.json()["notesCount"] == 2
