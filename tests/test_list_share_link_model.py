"""Liste paylaşım linki tablosunun (`ListShareLink` modeli) migration'ı, tekliği ve listeyle silinmesi."""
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
from conduit.models.reading_list import ReadingList
from conduit.models.user import User

ROOT = Path(__file__).resolve().parents[1]
# Liste paylaşım linkinden önceki son revision.
BEFORE_LIST_SHARE_LINKS = "0031"


@pytest.fixture
def scratch() -> Iterator[str]:
    """Boş, geçici bir schema'ya bağlanan veritabanı adresi."""
    schema = f"list_share_link_migration_{secrets.token_hex(4)}"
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


def test_migration_adds_empty_list_share_links_for_existing_lists(scratch, record_property):
    record_property("wi", "add-reading-list-share-link#1.1")
    _upgrade(scratch, BEFORE_LIST_SHARE_LINKS)
    engine = create_engine(scratch)
    try:
        with engine.begin() as conn:
            user_id = conn.execute(
                text(
                    "INSERT INTO users (username, email, password_hash) "
                    "VALUES ('owner', 'owner@jake.jake', 'x') RETURNING id"
                )
            ).scalar_one()
            list_id = conn.execute(
                text(
                    "INSERT INTO reading_lists (user_id, name, name_key, created_at) "
                    "VALUES (:user_id, 'Tatil', 'tatil', now()) RETURNING id"
                ),
                {"user_id": user_id},
            ).scalar_one()

        _upgrade(scratch, "head")

        from conduit.models.list_share_link import ListShareLink

        count = select(func.count()).select_from(ListShareLink)
        with Session(engine) as session:
            before = session.scalar(count)
            session.add(ListShareLink(list_id=list_id, token="t" * 22))
            session.commit()
            after = session.scalar(count)
    finally:
        engine.dispose()

    assert (before, after) == (0, 1)


def _lists(session):
    """Bir kullanıcı ve iki listesi; listelerin id'lerini döner."""
    owner = User(username="list-share-model", email="list-share-model@jake.jake", password_hash="x")
    session.add(owner)
    session.commit()
    lists = [ReadingList(user_id=owner.id, name=name, name_key=name) for name in ("bir", "iki")]
    session.add_all(lists)
    session.commit()
    return [item.id for item in lists]


def _count(session):
    from conduit.models.list_share_link import ListShareLink

    return session.scalar(select(func.count()).select_from(ListShareLink))


def test_list_has_only_one_link(session, record_property):
    record_property("wi", "add-reading-list-share-link#1.1")
    from conduit.models.list_share_link import ListShareLink

    first, _ = _lists(session)
    session.add(ListShareLink(list_id=first, token="a" * 22))
    session.commit()
    session.expunge_all()

    session.add(ListShareLink(list_id=first, token="b" * 22))
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()

    assert _count(session) == 1


def test_database_removes_link_with_its_list(session, record_property):
    record_property("wi", "add-reading-list-share-link#1.1")
    from conduit.models.list_share_link import ListShareLink

    first, second = _lists(session)
    session.add_all([ListShareLink(list_id=first, token="a" * 22), ListShareLink(list_id=second, token="b" * 22)])
    session.commit()
    session.expunge_all()

    session.execute(delete(ReadingList).where(ReadingList.id == first))
    session.commit()

    assert session.scalars(select(ListShareLink.list_id)).all() == [second]


def test_database_removes_link_with_the_owners_account(session, record_property):
    record_property("wi", "add-reading-list-share-link#1.1")
    from conduit.models.list_share_link import ListShareLink

    first, _ = _lists(session)
    session.add(ListShareLink(list_id=first, token="a" * 22))
    session.commit()
    session.expunge_all()

    session.execute(delete(User).where(User.username == "list-share-model"))
    session.commit()

    assert _count(session) == 0
