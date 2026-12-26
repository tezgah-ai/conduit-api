"""`comments.edited_at` kolonunun modeli ve migration'ı."""
import os
import secrets
import subprocess
import sys
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect, make_url, text

from conduit.core.config import database_url

ROOT = Path(__file__).resolve().parents[1]
# `edited_at` kolonundan önceki son revision.
BEFORE_EDITING = "0009"


@pytest.fixture
def scratch() -> Iterator[tuple[str, str]]:
    """Boş, geçici bir schema: `(schema adı, o schema'ya bağlanan veritabanı adresi)`."""
    schema = f"comment_edit_migration_{secrets.token_hex(4)}"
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


def test_migration_adds_nullable_edited_at_and_keeps_existing_comments(scratch, record_property):
    record_property("wi", "add-comment-editing#1.1")
    schema, url = scratch
    _upgrade(url, BEFORE_EDITING)
    engine = create_engine(url)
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
            conn.execute(
                text(
                    "INSERT INTO comments (body, article_id, author_id, created_at, updated_at) "
                    "VALUES ('eski yorum', :article_id, :author_id, now(), now())"
                ),
                {"article_id": article_id, "author_id": author_id},
            )

        _upgrade(url, "head")

        columns = {column["name"]: column for column in inspect(engine).get_columns("comments", schema=schema)}
        assert "edited_at" in columns
        assert columns["edited_at"]["nullable"] is True
        with engine.connect() as conn:
            rows = conn.execute(text("SELECT body, edited_at, updated_at = created_at FROM comments")).all()
    finally:
        engine.dispose()

    assert [tuple(row) for row in rows] == [("eski yorum", None, True)]


@pytest.mark.parametrize(
    ("values", "expected"),
    [({}, None), ({"edited_at": datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)}, datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC))],
    ids=["default", "edited"],
)
def test_comment_persists_edited_at(session, record_property, values, expected):
    record_property("wi", "add-comment-editing#1.1")
    from conduit.models.article import Article
    from conduit.models.comment import Comment
    from conduit.models.user import User

    author = User(username="edit-model", email="edit-model@jake.jake", password_hash="x")
    article = Article(slug="edit-model-article", title="t", description="d", body="b", tag_list=[], author=author)
    comment = Comment(body="Yorum metni", article=article, author=author, **values)
    session.add(comment)
    session.commit()
    comment_id = comment.id
    session.expunge_all()

    assert session.get(Comment, comment_id).edited_at == expected
