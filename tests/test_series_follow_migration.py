"""Seri takibi tablosunun (`SeriesFollow` modeli) migration'ı, benzersizliği ve kullanıcıyla silinmesi."""
import os
import secrets
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import create_engine, delete, func, make_url, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from conduit.core.config import database_url

ROOT = Path(__file__).resolve().parents[1]
# Seri takibinden önceki son revision.
BEFORE_SERIES_FOLLOWS = "0025"


@pytest.fixture
def scratch() -> Iterator[str]:
    """Boş, geçici bir schema'ya bağlanan veritabanı adresi."""
    schema = f"series_follow_migration_{secrets.token_hex(4)}"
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


def test_migration_adds_empty_series_follows_for_existing_users(scratch, record_property):
    record_property("wi", "add-series-follow-notifications#1.1")
    _upgrade(scratch, BEFORE_SERIES_FOLLOWS)
    engine = create_engine(scratch)
    try:
        with engine.begin() as conn:
            follower_id, author_id = (
                conn.execute(
                    text(
                        "INSERT INTO users (username, email, password_hash) "
                        "VALUES (:name, :email, 'x') RETURNING id"
                    ),
                    {"name": name, "email": f"{name}@jake.jake"},
                ).scalar_one()
                for name in ("follower", "author")
            )

        _upgrade(scratch, "head")

        from conduit.models.series_follow import SeriesFollow

        count = select(func.count()).select_from(SeriesFollow)
        with Session(engine) as session:
            before = session.scalar(count)
            session.add(SeriesFollow(follower_id=follower_id, author_id=author_id, series_key="go"))
            session.commit()
            after = session.scalar(count)
    finally:
        engine.dispose()

    assert (before, after) == (0, 1)


def _users(session):
    """Üç kullanıcı ekler; id'lerini döner."""
    from conduit.models.user import User

    added = [
        User(username=f"series-model-{n}", email=f"series-model-{n}@jake.jake", password_hash="x") for n in (1, 2, 3)
    ]
    session.add_all(added)
    session.commit()
    return [user.id for user in added]


def test_follower_has_one_row_per_author_and_series(session, record_property):
    record_property("wi", "add-series-follow-notifications#1.1")
    from conduit.models.series_follow import SeriesFollow

    follower, author, other = _users(session)
    session.add_all(
        [
            SeriesFollow(follower_id=follower, author_id=author, series_key="go"),
            SeriesFollow(follower_id=follower, author_id=author, series_key="rust"),
            SeriesFollow(follower_id=follower, author_id=other, series_key="go"),
            SeriesFollow(follower_id=other, author_id=author, series_key="go"),
        ]
    )
    session.commit()
    session.expunge_all()

    session.add(SeriesFollow(follower_id=follower, author_id=author, series_key="go"))
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()

    assert session.scalar(select(func.count()).select_from(SeriesFollow)) == 4


@pytest.mark.parametrize("gone", [0, 1], ids=["follower", "author"])
def test_database_removes_row_with_follower_or_author(session, record_property, gone):
    record_property("wi", "add-series-follow-notifications#1.1")
    from conduit.models.series_follow import SeriesFollow
    from conduit.models.user import User

    follower, author, _ = _users(session)
    session.add(SeriesFollow(follower_id=follower, author_id=author, series_key="go"))
    session.commit()
    session.expunge_all()

    session.execute(delete(User).where(User.id == (follower, author)[gone]))
    session.commit()

    assert session.scalar(select(func.count()).select_from(SeriesFollow)) == 0
