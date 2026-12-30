"""Profil adreslerinin migration'ı: var olan kullanıcıların listesi boştur."""
import os
import secrets
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, make_url, text
from sqlalchemy.orm import Session

from conduit.core.config import database_url
from conduit.core.database import get_session
from conduit.main import app

ROOT = Path(__file__).resolve().parents[1]
# Profil adreslerinden önceki son revision.
BEFORE_PROFILE_LINKS = "0044"


@pytest.fixture
def scratch() -> Iterator[str]:
    """Boş, geçici bir schema'ya bağlanan veritabanı adresi."""
    schema = f"profile_links_migration_{secrets.token_hex(4)}"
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


def test_migration_gives_existing_users_an_empty_link_list(scratch, record_property):
    record_property("wi", "add-profile-links#1.1")
    _upgrade(scratch, BEFORE_PROFILE_LINKS)
    engine = create_engine(scratch)

    def override() -> Iterator[Session]:
        with Session(engine) as session:
            yield session

    try:
        with engine.begin() as conn:
            conn.execute(
                text("INSERT INTO users (username, email, password_hash) VALUES ('eski', 'eski@jake.jake', 'x')")
            )

        _upgrade(scratch, "head")

        app.dependency_overrides[get_session] = override
        with TestClient(app) as client:
            response = client.get("/api/profiles/eski")
    finally:
        app.dependency_overrides.clear()
        engine.dispose()

    assert response.status_code == 200
    assert response.json()["profile"]["links"] == []
