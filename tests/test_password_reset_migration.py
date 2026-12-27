"""`password_reset_tokens` tablosunun migration'ı."""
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
# Reset token tablosundan önceki son revision.
BEFORE_RESET = "0013"


@pytest.fixture
def scratch() -> Iterator[tuple[str, str]]:
    """Boş, geçici bir schema: `(schema adı, o schema'ya bağlanan veritabanı adresi)`."""
    schema = f"password_reset_migration_{secrets.token_hex(4)}"
    admin = create_engine(database_url())
    with admin.begin() as conn:
        conn.execute(text(f"CREATE SCHEMA {schema}"))
    url = make_url(database_url()).update_query_dict({"options": f"-csearch_path={schema}"})
    try:
        yield schema, url.render_as_string(hide_password=False)
    finally:
        with admin.begin() as conn:
            conn.execute(text(f"DROP SCHEMA {schema} CASCADE"))
        admin.dispose()


def _alembic(url: str, *args: str) -> str:
    result = subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=ROOT,
        env={**os.environ, "DATABASE_URL": url},
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout


def test_migration_adds_the_reset_token_table_on_a_single_head(scratch, record_property):
    record_property("wi", "add-password-reset#1.1")
    schema, url = scratch
    _alembic(url, "upgrade", BEFORE_RESET)
    engine = create_engine(url)
    try:
        assert not inspect(engine).has_table("password_reset_tokens", schema=schema)

        _alembic(url, "upgrade", "head")

        inspector = inspect(engine)
        assert inspector.has_table("password_reset_tokens", schema=schema)
        columns = {column["name"] for column in inspector.get_columns("password_reset_tokens", schema=schema)}
        assert {"user_id", "token_hash", "expires_at"} <= columns
    finally:
        engine.dispose()

    assert len(_alembic(url, "heads").strip().splitlines()) == 1
