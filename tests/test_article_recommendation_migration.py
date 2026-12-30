"""Öneri migration'ı: `users.notify_recommendation` sütunu ve mevcut bildirimler."""
import os
import secrets
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect, make_url, text

from conduit.core.config import database_url

ROOT = Path(__file__).resolve().parents[1]
# Yazı önerilerinden önceki son revision.
BEFORE_RECOMMENDATIONS = "0043"


@pytest.fixture
def scratch() -> Iterator[tuple[str, str]]:
    """Boş, geçici bir schema'ya bağlanan veritabanı adresi ve schema adı."""
    schema = f"recommendation_migration_{secrets.token_hex(4)}"
    admin = create_engine(database_url())
    with admin.begin() as conn:
        conn.execute(text(f"CREATE SCHEMA {schema}"))
    url = make_url(database_url()).update_query_dict({"options": f"-csearch_path={schema}"})
    try:
        yield url.render_as_string(hide_password=False), schema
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


def _insert_user(conn, username):
    """Tercih sütunlarını vermeden kullanıcı ekler ve `id`sini döner."""
    query = text(
        "INSERT INTO users (username, email, password_hash) VALUES (:username, :email, 'x') RETURNING id"
    )
    return conn.execute(query, {"username": username, "email": f"{username}@jake.jake"}).scalar_one()


def test_migration_enables_recommendation_and_keeps_notifications(scratch, record_property):
    record_property("wi", "add-article-recommendations#1.2")
    url, schema = scratch
    _upgrade(url, BEFORE_RECOMMENDATIONS)
    engine = create_engine(url)
    try:
        with engine.begin() as conn:
            ids = {"recipient": _insert_user(conn, "eski"), "actor": _insert_user(conn, "takipci")}
            conn.execute(
                text(
                    "INSERT INTO notifications (recipient_id, actor_id, type, created_at, read) "
                    "VALUES (:recipient, :actor, 'follow', now(), false)"
                ),
                ids,
            )

        _upgrade(url, "head")

        with engine.begin() as conn:
            _insert_user(conn, "yeni")
        columns = {column["name"]: column for column in inspect(engine).get_columns("users", schema=schema)}
        assert "notify_recommendation" in columns
        assert columns["notify_recommendation"]["nullable"] is False
        with engine.connect() as conn:
            enabled = conn.execute(text("SELECT notify_recommendation FROM users")).scalars().all()
            types = conn.execute(text("SELECT type FROM notifications")).scalars().all()
    finally:
        engine.dispose()

    assert enabled == [True, True, True]
    assert types == ["follow"]
