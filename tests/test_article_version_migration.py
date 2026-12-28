"""Makale sürümleri tablosunun modeli ve migration'ı: `conduit.models.article_version.ArticleVersion`.

Modelin alanları: `id`, `article_id`, `title`, `description`, `body`, `tag_list`, `saved_at`.
"""
import os
import secrets
import subprocess
import sys
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import create_engine, make_url, select, text
from sqlalchemy.orm import Session

from conduit.core.config import database_url

ROOT = Path(__file__).resolve().parents[1]
# Sürüm tablosundan önceki son revision.
BEFORE_VERSIONS = "0026"


@pytest.fixture
def scratch() -> Iterator[str]:
    """Boş, geçici bir schema'ya bağlanan veritabanı adresi."""
    schema = f"article_version_migration_{secrets.token_hex(4)}"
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


def test_migration_stores_versions_and_database_deletes_them_with_article(scratch, record_property):
    record_property("wi", "add-article-versions#1.1")
    _upgrade(scratch, BEFORE_VERSIONS)
    engine = create_engine(scratch)
    saved_at = datetime(2020, 1, 2, 3, 4, 5, 678000, tzinfo=UTC)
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

        from conduit.models.article_version import ArticleVersion

        with Session(engine) as session:
            # Bu işten önceki hâller geri getirilmez.
            assert session.scalars(select(ArticleVersion)).all() == []
            session.add(
                ArticleVersion(
                    article_id=article_id,
                    title="eski başlık",
                    description="eski açıklama",
                    body="eski gövde",
                    tag_list=["b", "a"],
                    saved_at=saved_at,
                )
            )
            session.commit()

        with Session(engine) as session:
            stored = session.scalars(select(ArticleVersion)).one()
            values = (stored.title, stored.description, stored.body, stored.tag_list, stored.saved_at)
            assert isinstance(stored.id, int)
            assert stored.article_id == article_id
        assert values == ("eski başlık", "eski açıklama", "eski gövde", ["b", "a"], saved_at)

        # ORM'siz silme: sürümleri veritabanı silmelidir.
        with engine.begin() as conn:
            conn.execute(text("DELETE FROM articles WHERE id = :id"), {"id": article_id})

        with Session(engine) as session:
            assert session.scalars(select(ArticleVersion)).all() == []
    finally:
        engine.dispose()
