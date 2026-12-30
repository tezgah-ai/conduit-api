"""Okuma geçmişi tablosunun (`ReadingHistory` modeli) ve `users.keep_reading_history` ayarının migration'ı.

Tablonun benzersizliği ve silmeyle temizlenmesi de burada doğrulanır.
"""
import os
import secrets
import subprocess
import sys
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import create_engine, delete, func, make_url, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from conduit.core.config import database_url

ROOT = Path(__file__).resolve().parents[1]
# Okuma geçmişinden önceki son revision.
BEFORE_READING_HISTORY = "0041"
READ_AT = datetime(2026, 1, 1, tzinfo=UTC)


@pytest.fixture
def scratch() -> Iterator[str]:
    """Boş, geçici bir schema'ya bağlanan veritabanı adresi."""
    schema = f"reading_history_migration_{secrets.token_hex(4)}"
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


def test_migration_enables_history_without_copying_old_reads(scratch, record_property):
    record_property("wi", "add-reading-history#1.1")
    _upgrade(scratch, BEFORE_READING_HISTORY)
    engine = create_engine(scratch)
    try:
        with engine.begin() as conn:
            author_id, reader_id = (
                conn.execute(
                    text(
                        "INSERT INTO users (username, email, password_hash) "
                        "VALUES (:name, :email, 'x') RETURNING id"
                    ),
                    {"name": name, "email": f"{name}@jake.jake"},
                ).scalar_one()
                for name in ("yazar", "okur")
            )
            article_id = conn.execute(
                text(
                    "INSERT INTO articles "
                    "(slug, title, description, body, tag_list, draft, author_id, created_at, updated_at) "
                    "VALUES ('old', 'old', 'd', 'b', '{}', false, :author_id, now(), now()) RETURNING id"
                ),
                {"author_id": author_id},
            ).scalar_one()
            conn.execute(
                text("INSERT INTO article_reads (article_id, user_id) VALUES (:article_id, :user_id)"),
                {"article_id": article_id, "user_id": reader_id},
            )

        _upgrade(scratch, "head")

        from conduit.models.reading_history import ReadingHistory
        from conduit.models.user import User

        with Session(engine) as session:
            assert session.scalar(select(func.count()).select_from(ReadingHistory)) == 0
            assert session.scalars(select(User.keep_reading_history)).all() == [True, True]
            session.add(ReadingHistory(user_id=reader_id, article_id=article_id, read_at=READ_AT))
            session.commit()
            assert session.scalar(select(ReadingHistory.read_at)) == READ_AT
        with engine.connect() as conn:
            reads = conn.execute(text("SELECT count(*) FROM article_reads")).scalar_one()
    finally:
        engine.dispose()

    assert reads == 1


def _models(session):
    """İki okuyucu ve yazarı ayrı bir kullanıcı olan iki makale; id'lerini döner."""
    from conduit.models.article import Article
    from conduit.models.user import User

    author, reader, other = (
        User(username=f"history-model-{n}", email=f"history-model-{n}@jake.jake", password_hash="x")
        for n in (1, 2, 3)
    )
    first, second = (
        Article(slug=f"history-model-{n}", title="t", description="d", body="b", tag_list=[], author=author)
        for n in (1, 2)
    )
    session.add_all([first, second, reader, other])
    session.commit()
    return reader.id, other.id, first.id, second.id


def _entry(user_id, article_id):
    from conduit.models.reading_history import ReadingHistory

    return ReadingHistory(user_id=user_id, article_id=article_id, read_at=READ_AT)


def test_user_has_only_one_history_row_per_article(session, record_property):
    record_property("wi", "add-reading-history#1.1")
    from conduit.models.reading_history import ReadingHistory

    reader_id, other_id, first_id, second_id = _models(session)
    session.add_all([_entry(reader_id, first_id), _entry(reader_id, second_id), _entry(other_id, first_id)])
    session.commit()
    session.expunge_all()

    session.add(_entry(reader_id, first_id))
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()

    assert session.scalar(select(func.count()).select_from(ReadingHistory)) == 3


@pytest.mark.parametrize("target", ["article", "user"])
def test_database_removes_history_with_its_article_or_user(session, record_property, target):
    record_property("wi", "add-reading-history#1.1")
    from conduit.models.article import Article
    from conduit.models.reading_history import ReadingHistory
    from conduit.models.user import User

    reader_id, other_id, first_id, second_id = _models(session)
    session.add_all([_entry(reader_id, first_id), _entry(other_id, second_id)])
    session.commit()
    session.expunge_all()

    model, row_id = (Article, first_id) if target == "article" else (User, reader_id)
    session.execute(delete(model).where(model.id == row_id))
    session.commit()

    assert session.scalars(select(ReadingHistory.user_id)).all() == [other_id]
