"""`comments.parent_id` kolonunun modeli ve migration'ı."""
import os
import secrets
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import create_engine, delete, inspect, make_url, select, text

from conduit.core.config import database_url

ROOT = Path(__file__).resolve().parents[1]
# `parent_id` kolonundan önceki son revision.
BEFORE_REPLIES = "0018"


@pytest.fixture
def scratch() -> Iterator[tuple[str, str]]:
    """Boş, geçici bir schema: `(schema adı, o schema'ya bağlanan veritabanı adresi)`."""
    schema = f"comment_reply_migration_{secrets.token_hex(4)}"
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


def test_migration_adds_nullable_parent_id_and_keeps_existing_comments(scratch, record_property):
    record_property("wi", "add-comment-replies#1.1")
    schema, url = scratch
    _upgrade(url, BEFORE_REPLIES)
    engine = create_engine(url)
    insert_comment = text(
        "INSERT INTO comments (body, article_id, author_id, created_at, updated_at) "
        "VALUES (:body, :article_id, :author_id, now(), now()) RETURNING id"
    )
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
                    "(slug, title, description, body, tag_list, author_id, created_at, updated_at) "
                    "VALUES ('old', 'old', 'd', 'b', '{}', :author_id, now(), now()) RETURNING id"
                ),
                {"author_id": author_id},
            ).scalar_one()
            owner = {"article_id": article_id, "author_id": author_id}
            first = conn.execute(insert_comment, {"body": "ilk", **owner}).scalar_one()
            second = conn.execute(insert_comment, {"body": "ikinci", **owner}).scalar_one()

        _upgrade(url, "head")

        columns = {column["name"]: column for column in inspect(engine).get_columns("comments", schema=schema)}
        assert "parent_id" in columns
        assert columns["parent_id"]["nullable"] is True
        with engine.begin() as conn:
            rows = conn.execute(text("SELECT body, parent_id FROM comments ORDER BY id")).all()
            assert [tuple(row) for row in rows] == [("ilk", None), ("ikinci", None)]
            # Üst yorum silinince veritabanı cevabın kolonunu boşaltır.
            link = text("UPDATE comments SET parent_id = :first WHERE id = :second")
            conn.execute(link, {"first": first, "second": second})
            conn.execute(text("DELETE FROM comments WHERE id = :first"), {"first": first})
            rows = conn.execute(text("SELECT body, parent_id FROM comments")).all()
    finally:
        engine.dispose()

    assert [tuple(row) for row in rows] == [("ikinci", None)]


def test_deleting_parent_comment_in_database_keeps_reply_without_parent(session, record_property):
    record_property("wi", "add-comment-replies#1.1")
    from conduit.models.article import Article
    from conduit.models.comment import Comment
    from conduit.models.user import User

    author = User(username="reply-model", email="reply-model@jake.jake", password_hash="x")
    article = Article(slug="reply-model-article", title="t", description="d", body="b", tag_list=[], author=author)
    parent = Comment(body="üst", article=article, author=author)
    session.add(parent)
    session.commit()
    reply = Comment(body="cevap", article=article, author=author, parent_id=parent.id)
    session.add(reply)
    session.commit()
    parent_id, reply_id = parent.id, reply.id
    assert parent.parent_id is None
    assert reply.parent_id == parent_id
    session.expunge_all()

    session.execute(delete(Comment).where(Comment.id == parent_id))
    session.commit()

    rows = session.execute(select(Comment.id, Comment.parent_id).where(Comment.id.in_([parent_id, reply_id]))).all()
    assert [tuple(row) for row in rows] == [(reply_id, None)]
