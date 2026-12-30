"""`users.weekly_reading_goal` sütununun migration'ı."""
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
# Okuma hedefinden önceki son revision.
BEFORE_READING_GOAL = "0044"


@pytest.fixture
def scratch() -> Iterator[tuple[str, str]]:
    """Boş, geçici bir schema'ya bağlanan veritabanı adresi ve schema adı."""
    schema = f"reading_goal_migration_{secrets.token_hex(4)}"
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


def test_migration_adds_empty_goal_to_existing_accounts(scratch, record_property):
    record_property("wi", "add-weekly-reading-goal#1.1")
    url, schema = scratch
    _upgrade(url, BEFORE_READING_GOAL)
    engine = create_engine(url)
    try:
        with engine.begin() as conn:
            conn.execute(
                text("INSERT INTO users (username, email, password_hash) VALUES ('eski', 'eski@jake.jake', 'x')")
            )

        _upgrade(url, "head")

        columns = {column["name"]: column for column in inspect(engine).get_columns("users", schema=schema)}
        assert "weekly_reading_goal" in columns
        assert columns["weekly_reading_goal"]["nullable"] is True

        from conduit.models.user import User

        with Session(engine) as session:
            assert session.scalars(select(User.weekly_reading_goal)).all() == [None]
    finally:
        engine.dispose()
