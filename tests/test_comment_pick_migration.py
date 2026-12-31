"""`comments.picked` kolonunun modeli ve migration'ı: makale başına en çok bir seçim."""
import os
import secrets
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import create_engine, make_url, text
from sqlalchemy.exc import IntegrityError

from conduit.core.config import database_url

ROOT = Path(__file__).resolve().parents[1]
# `picked` kolonundan önceki son revision.
BEFORE_PICK = "0049"


@pytest.fixture
def scratch() -> Iterator[str]:
    """Boş, geçici bir schema'ya bağlanan veritabanı adresi."""
    schema = f"comment_pick_migration_{secrets.token_hex(4)}"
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


def test_migration_leaves_existing_comments_unpicked(scratch, record_property):
    record_property("wi", "add-featured-comment#1.1")
    _upgrade(scratch, BEFORE_PICK)
    engine = create_engine(scratch)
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
            for body in ("eski", "öteki"):
                conn.execute(
                    text(
                        "INSERT INTO comments (body, article_id, author_id, created_at, updated_at) "
                        "VALUES (:body, :article_id, :author_id, now(), now())"
                    ),
                    {"body": body, "article_id": article_id, "author_id": author_id},
                )

        _upgrade(scratch, "head")

        with engine.connect() as conn:
            rows = conn.execute(text("SELECT body, picked FROM comments ORDER BY id")).all()
    finally:
        engine.dispose()

    assert [tuple(row) for row in rows] == [("eski", False), ("öteki", False)]


def _article(slug, author):
    from conduit.models.article import Article

    return Article(slug=slug, title="t", description="d", body="b", tag_list=[], author=author)


def _author():
    from conduit.models.user import User

    return User(username="pick-model", email="pick-model@jake.jake", password_hash="x")


def test_each_article_can_have_one_picked_and_many_unpicked_comments(session, record_property):
    record_property("wi", "add-featured-comment#1.1")
    from conduit.models.comment import Comment

    author = _author()
    first, second = _article("pick-model-1", author), _article("pick-model-2", author)
    comments = [
        Comment(body="a", article=first, author=author, picked=True),
        Comment(body="b", article=first, author=author),
        Comment(body="c", article=first, author=author),
        Comment(body="d", article=second, author=author, picked=True),
    ]
    session.add_all(comments)
    session.commit()
    ids = [comment.id for comment in comments]
    session.expunge_all()

    assert [session.get(Comment, i).picked for i in ids] == [True, False, False, True]


def test_database_rejects_second_picked_comment_of_an_article(session, record_property):
    record_property("wi", "add-featured-comment#1.1")
    from conduit.models.comment import Comment

    author = _author()
    article = _article("pick-model", author)
    session.add(Comment(body="a", article=article, author=author, picked=True))
    session.commit()

    session.add(Comment(body="b", article=article, author=author, picked=True))

    with pytest.raises(IntegrityError):
        session.commit()
