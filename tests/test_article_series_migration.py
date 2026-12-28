"""Makalenin seri adı ve karşılaştırma anahtarı kolonlarının migration'ı."""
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
# Seri kolonlarından önceki son revision.
BEFORE_SERIES = "0024"


@pytest.fixture
def scratch() -> Iterator[str]:
    """Boş, geçici bir schema'ya bağlanan veritabanı adresi."""
    schema = f"article_series_migration_{secrets.token_hex(4)}"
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


def test_migration_adds_indexed_series_columns_and_keeps_existing_articles(scratch, record_property):
    record_property("wi", "add-article-series#1.1")
    _upgrade(scratch, BEFORE_SERIES)
    engine = create_engine(scratch)
    try:
        with engine.begin() as conn:
            author_id = conn.execute(
                text(
                    "INSERT INTO users (username, email, password_hash) "
                    "VALUES ('migration', 'migration@jake.jake', 'x') RETURNING id"
                )
            ).scalar_one()
            conn.execute(
                text(
                    "INSERT INTO articles "
                    "(slug, title, description, body, tag_list, draft, author_id, created_at, updated_at) "
                    "VALUES ('old', 'old', 'd', 'b', '{}', false, :author_id, now(), now())"
                ),
                {"author_id": author_id},
            )

        _upgrade(scratch, "head")

        from conduit.models.article import Article

        with Session(engine) as session:
            rows = session.execute(select(Article.slug, Article.series, Article.series_key)).all()
        indexes = inspect(engine).get_indexes("articles")
    finally:
        engine.dispose()

    assert [tuple(row) for row in rows] == [("old", None, None)]
    assert any(set(index["column_names"]) == {"author_id", "series_key"} for index in indexes)
