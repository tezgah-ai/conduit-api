"""Yazım önerisi tablosunun (`TypoSuggestion` modeli) migration'ı, benzersizliği ve silmeyle temizlenmesi."""
import os
import random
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
# Yazım önerilerinden önceki son revision.
BEFORE_TYPO_SUGGESTIONS = "0034"


@pytest.fixture
def scratch() -> Iterator[str]:
    """Boş, geçici bir schema'ya bağlanan veritabanı adresi."""
    schema = f"typo_suggestion_migration_{secrets.token_hex(4)}"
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


def test_migration_adds_empty_typo_suggestions_and_keeps_existing_notifications(scratch, record_property):
    record_property("wi", "add-typo-suggestions#1.1")
    _upgrade(scratch, BEFORE_TYPO_SUGGESTIONS)
    engine = create_engine(scratch)
    try:
        with engine.begin() as conn:
            insert_user = text(
                "INSERT INTO users (username, email, password_hash) "
                "VALUES (:name, :email, 'x') RETURNING id"
            )
            author_id, sender_id = (
                conn.execute(insert_user, {"name": name, "email": f"{name}@jake.jake"}).scalar_one()
                for name in ("writer", "sender")
            )
            article_id = conn.execute(
                text(
                    "INSERT INTO articles "
                    "(slug, title, description, body, tag_list, draft, author_id, created_at, updated_at) "
                    "VALUES ('old', 'old', 'd', 'b', '{}', false, :user_id, now(), now()) RETURNING id"
                ),
                {"user_id": author_id},
            ).scalar_one()
            conn.execute(
                text(
                    "INSERT INTO notifications (recipient_id, actor_id, type, created_at, read) "
                    "VALUES (:recipient, :actor, 'follow', now(), false)"
                ),
                {"recipient": author_id, "actor": sender_id},
            )

        _upgrade(scratch, "head")

        from conduit.models.typo_suggestion import TypoSuggestion

        with Session(engine) as session:
            assert session.scalar(select(func.count()).select_from(TypoSuggestion)) == 0
            session.add(
                TypoSuggestion(
                    article_id=article_id,
                    sender_id=sender_id,
                    original="Herkez",
                    correction="Herkes",
                    status="pending",
                )
            )
            session.commit()
            stored = session.execute(
                select(TypoSuggestion.original, TypoSuggestion.correction, TypoSuggestion.status)
            ).one()
            assert tuple(stored) == ("Herkez", "Herkes", "pending")
            assert session.scalar(select(TypoSuggestion.created_at)) is not None
        with engine.connect() as conn:
            rows = conn.execute(text("SELECT type, read FROM notifications")).all()
    finally:
        engine.dispose()

    assert [tuple(row) for row in rows] == [("follow", False)]


def _models(session):
    """Bir yazar, iki gönderen ve yazarın iki makalesi; id'lerini döner."""
    from conduit.models.article import Article
    from conduit.models.user import User

    author, sender, other = (
        User(username=f"typo-model-{n}", email=f"typo-model-{n}@jake.jake", password_hash="x") for n in (1, 2, 3)
    )
    first, second = (
        Article(slug=f"typo-model-{n}", title="t", description="d", body="b", tag_list=[], author=author)
        for n in (1, 2)
    )
    session.add_all([first, second, sender, other])
    session.commit()
    return sender.id, other.id, first.id, second.id


def _suggestion(sender_id, article_id, original="yanlış", correction="doğru"):
    from conduit.models.typo_suggestion import TypoSuggestion

    return TypoSuggestion(
        article_id=article_id, sender_id=sender_id, original=original, correction=correction, status="pending"
    )


def _count(session):
    from conduit.models.typo_suggestion import TypoSuggestion

    return session.scalar(select(func.count()).select_from(TypoSuggestion))


def _long_text(seed):
    """1000 karakterlik, sıkıştırılamayan, her karakteri birden çok byte tutan metin."""
    generator = random.Random(seed)
    return "".join(chr(generator.randrange(0x4E00, 0x9FFF)) for _ in range(1000))


@pytest.mark.parametrize("long", [False, True], ids=["short", "1000-characters"])
def test_same_sender_article_and_texts_have_only_one_row(session, record_property, long):
    record_property("wi", "add-typo-suggestions#1.1")
    sender_id, other_id, first_id, second_id = _models(session)
    original, correction, changed = (_long_text(n) for n in (1, 2, 3)) if long else ("yanlış", "doğru", "başka")
    session.add_all(
        [
            _suggestion(sender_id, first_id, original, correction),
            _suggestion(other_id, first_id, original, correction),
            _suggestion(sender_id, second_id, original, correction),
            _suggestion(sender_id, first_id, changed, correction),
            _suggestion(sender_id, first_id, original, changed),
        ]
    )
    session.commit()
    session.expunge_all()

    session.add(_suggestion(sender_id, first_id, original, correction))
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()

    assert _count(session) == 5


@pytest.mark.parametrize("target", ["article", "sender"])
def test_database_removes_suggestions_with_their_article_or_sender(session, record_property, target):
    record_property("wi", "add-typo-suggestions#1.1")
    from conduit.models.article import Article
    from conduit.models.user import User

    sender_id, other_id, first_id, second_id = _models(session)
    session.add_all([_suggestion(sender_id, first_id), _suggestion(other_id, second_id)])
    session.commit()
    session.expunge_all()

    model, row_id = (Article, first_id) if target == "article" else (User, sender_id)
    session.execute(delete(model).where(model.id == row_id))
    session.commit()

    assert _count(session) == 1
