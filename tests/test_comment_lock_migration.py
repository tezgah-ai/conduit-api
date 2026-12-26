"""`articles.comments_closed` kolonunun modeli ve migration'ı."""
import os
import secrets
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import Boolean, create_engine, inspect, make_url, text

from conduit.core.config import database_url

ROOT = Path(__file__).resolve().parents[1]
# `comments_closed` kolonundan önceki son revision.
BEFORE_LOCKING = "0011"


@pytest.fixture
def scratch() -> Iterator[tuple[str, str]]:
    """Boş, geçici bir schema: `(schema adı, o schema'ya bağlanan veritabanı adresi)`."""
    schema = f"comment_lock_migration_{secrets.token_hex(4)}"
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


def _upgrade(url: str, revision: str) -> None:
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", revision],
        cwd=ROOT,
        env={**os.environ, "DATABASE_URL": url},
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr


def test_migration_leaves_existing_articles_open_to_comments(scratch, record_property):
    record_property("wi", "close-article-comments#1.1")
    schema, url = scratch
    _upgrade(url, BEFORE_LOCKING)
    engine = create_engine(url)
    try:
        with engine.begin() as conn:
            author_id = conn.execute(
                text(
                    "INSERT INTO users (username, email, password_hash) "
                    "VALUES ('migration', 'migration@jake.jake', 'x') RETURNING id"
                )
            ).scalar_one()
            for slug, draft in (("published", False), ("draft", True)):
                conn.execute(
                    text(
                        "INSERT INTO articles "
                        "(slug, title, description, body, tag_list, draft, author_id, created_at, updated_at) "
                        "VALUES (:slug, :slug, 'd', 'b', '{}', :draft, :author_id, now(), now())"
                    ),
                    {"slug": slug, "draft": draft, "author_id": author_id},
                )

        _upgrade(url, "head")

        columns = {column["name"]: column for column in inspect(engine).get_columns("articles", schema=schema)}
        assert "comments_closed" in columns
        assert isinstance(columns["comments_closed"]["type"], Boolean)
        assert columns["comments_closed"]["nullable"] is False
        with engine.connect() as conn:
            rows = conn.execute(
                text("SELECT slug, comments_closed, updated_at = created_at FROM articles ORDER BY slug")
            ).all()
    finally:
        engine.dispose()

    assert [tuple(row) for row in rows] == [("draft", False, True), ("published", False, True)]


@pytest.mark.parametrize(
    ("values", "expected"),
    [({}, False), ({"comments_closed": True}, True)],
    ids=["default", "closed"],
)
def test_article_persists_comments_closed(session, record_property, values, expected):
    record_property("wi", "close-article-comments#1.1")
    from conduit.models.article import Article
    from conduit.models.user import User

    author = User(username="lock-model", email="lock-model@jake.jake", password_hash="x")
    article = Article(
        slug="lock-model-article", title="t", description="d", body="b", tag_list=[], author=author, **values
    )
    session.add(article)
    session.commit()
    article_id = article.id
    session.expunge_all()

    assert session.get(Article, article_id).comments_closed is expected
