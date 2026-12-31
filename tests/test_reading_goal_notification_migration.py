"""`goal` bildirimi migration'ı: `users.notify_goal` sütunu ve son bildirimin haftası."""
import os
import secrets
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect, make_url, select, text
from sqlalchemy.orm import Session

from conduit.core.config import database_url

ROOT = Path(__file__).resolve().parents[1]
# Hedef bildiriminden önceki son revision.
BEFORE_GOAL_NOTIFICATION = "0047"


@pytest.fixture
def scratch() -> Iterator[tuple[str, str]]:
    """Boş, geçici bir schema'ya bağlanan veritabanı adresi ve schema adı."""
    schema = f"goal_notification_migration_{secrets.token_hex(4)}"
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


def _insert_user(engine, username):
    """Yeni sütunları vermeden kullanıcı ekler."""
    with engine.begin() as conn:
        conn.execute(
            text("INSERT INTO users (username, email, password_hash) VALUES (:username, :email, 'x')"),
            {"username": username, "email": f"{username}@jake.jake"},
        )


def test_migration_enables_goal_for_existing_and_new_accounts(scratch, record_property):
    record_property("wi", "add-reading-goal-notification#1.1")
    url, schema = scratch
    _upgrade(url, BEFORE_GOAL_NOTIFICATION)
    engine = create_engine(url)
    try:
        _insert_user(engine, "eski")

        _upgrade(url, "head")

        _insert_user(engine, "yeni")
        columns = {column["name"]: column for column in inspect(engine).get_columns("users", schema=schema)}
        assert "notify_goal" in columns
        assert columns["notify_goal"]["nullable"] is False
        with engine.connect() as conn:
            enabled = conn.execute(text("SELECT notify_goal FROM users")).scalars().all()

        from conduit.models.user import User

        # Modelin bütün sütunları migration'dan sonra okunabilir.
        with Session(engine) as session:
            usernames = [user.username for user in session.scalars(select(User).order_by(User.username))]
    finally:
        engine.dispose()

    assert enabled == [True, True]
    assert usernames == ["eski", "yeni"]
