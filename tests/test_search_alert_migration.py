"""Kayıtlı arama bildirimi migration'ı: mevcut aramaların `notify` değeri `false` olur."""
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
# Arama bildiriminden önceki son revision.
BEFORE_SEARCH_ALERTS = "0051"


@pytest.fixture
def scratch() -> Iterator[tuple[str, str]]:
    """Boş, geçici bir schema'ya bağlanan veritabanı adresi ve schema adı."""
    schema = f"search_alert_migration_{secrets.token_hex(4)}"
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


@pytest.mark.parametrize("task", ["1.1", "1.6"])
def test_migration_turns_notify_off_for_existing_searches(scratch, record_property, task):
    record_property("wi", f"add-saved-search-alerts#{task}")
    url, schema = scratch
    _upgrade(url, BEFORE_SEARCH_ALERTS)
    engine = create_engine(url)
    try:
        with engine.begin() as conn:
            user_id = conn.execute(
                text(
                    "INSERT INTO users (username, email, password_hash) "
                    "VALUES ('searcher', 'searcher@jake.jake', 'x') RETURNING id"
                )
            ).scalar_one()
            conn.execute(
                text("INSERT INTO saved_searches (user_id, name, name_key, q) VALUES (:user, 'eski', 'eski', 'go')"),
                {"user": user_id},
            )

        _upgrade(url, "head")

        columns = {column["name"]: column for column in inspect(engine).get_columns("saved_searches", schema=schema)}
        assert "notify" in columns
        assert columns["notify"]["nullable"] is False

        from conduit.models.saved_search import SavedSearch

        with Session(engine) as session:
            session.add(SavedSearch(user_id=user_id, name="yeni", name_key="yeni", q="go", period=None, sort=None))
            session.commit()
            found = session.execute(select(SavedSearch.name, SavedSearch.notify).order_by(SavedSearch.id)).all()
    finally:
        engine.dispose()

    assert [tuple(row) for row in found] == [("eski", False), ("yeni", False)]
