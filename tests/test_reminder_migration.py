"""Hatırlatma migration'ı: `article_reminders` tablosu, tekillik ve birlikte silme."""
import os
import secrets
import subprocess
import sys
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine, delete, func, inspect, make_url, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from conduit.core.config import database_url
from conduit.models.article import Article
from conduit.models.user import User

ROOT = Path(__file__).resolve().parents[1]
# Hatırlatmalardan önceki son revision.
BEFORE_REMINDERS = "0053"


@pytest.fixture
def scratch() -> Iterator[tuple[str, str]]:
    """Boş, geçici bir schema'ya bağlanan veritabanı adresi ve schema adı."""
    schema = f"reminder_migration_{secrets.token_hex(4)}"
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


def _insert_user(conn, username):
    query = text(
        "INSERT INTO users (username, email, password_hash) VALUES (:username, :email, 'x') RETURNING id"
    )
    return conn.execute(query, {"username": username, "email": f"{username}@jake.jake"}).scalar_one()


def test_migration_adds_unique_reminders_that_go_with_user_and_article(scratch, record_property):
    record_property("wi", "add-article-reminders#1.1")
    from conduit.models.article_reminder import ArticleReminder

    url, schema = scratch
    _upgrade(url, BEFORE_REMINDERS)
    engine = create_engine(url)
    try:
        with engine.begin() as conn:
            writer, ali, ayse = (_insert_user(conn, name) for name in ("yazar", "ali", "ayse"))

        _upgrade(url, "head")

        columns = {
            column["name"]: column
            for column in inspect(engine).get_columns(ArticleReminder.__tablename__, schema=schema)
        }
        assert columns["remind_at"]["nullable"] is False
        assert columns["remind_at"]["type"].timezone is True

        later = datetime.now(UTC) + timedelta(days=1)
        count = select(func.count()).select_from(ArticleReminder)
        with Session(engine) as session:
            article = Article(
                slug="makale", title="Makale", description="d", body="b", tag_list=[], author_id=writer
            )
            session.add(article)
            session.commit()
            article_id = article.id
            session.add_all(
                ArticleReminder(user_id=user_id, article_id=article_id, remind_at=later)
                for user_id in (ali, ayse)
            )
            session.commit()

            session.add(ArticleReminder(user_id=ali, article_id=article_id, remind_at=later + timedelta(days=1)))
            with pytest.raises(IntegrityError):
                session.commit()
            session.rollback()

            session.execute(delete(User).where(User.id == ali))
            session.commit()
            assert session.execute(count).scalar_one() == 1

            session.execute(delete(Article).where(Article.id == article_id))
            session.commit()
            assert session.execute(count).scalar_one() == 0
    finally:
        engine.dispose()
