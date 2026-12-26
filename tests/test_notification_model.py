"""`Notification` modeli ve `notifications` tablosunun migration'ı."""
import os
import secrets
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import create_engine, delete, inspect, make_url, select, text
from sqlalchemy.exc import IntegrityError

from conduit.core.config import database_url

ROOT = Path(__file__).resolve().parents[1]
# Bildirim tablosundan önceki son revision.
BEFORE_NOTIFICATIONS = "0008"


def _data(session):
    """Alıcı (makalenin yazarı), eylemi yapan ve alıcının makalesi."""
    from conduit.models.article import Article
    from conduit.models.user import User

    recipient = User(username="bildirim-alici", email="bildirim-alici@jake.jake", password_hash="x")
    actor = User(username="bildirim-yapan", email="bildirim-yapan@jake.jake", password_hash="x")
    article = Article(slug="bildirim-makalesi", title="t", description="d", body="b", tag_list=[], author=recipient)
    session.add_all([recipient, actor, article])
    session.commit()
    return recipient, actor, article


def _new_comment(session, article, author):
    from conduit.models.comment import Comment

    comment = Comment(body="Yorum", article=article, author=author)
    session.add(comment)
    session.commit()
    return comment


def _add(session, recipient, actor, kind, article=None, comment=None):
    from conduit.models.notification import Notification

    notification = Notification(
        recipient_id=recipient.id,
        actor_id=actor.id,
        type=kind,
        article_id=None if article is None else article.id,
        comment_id=None if comment is None else comment.id,
    )
    session.add(notification)
    session.commit()
    return notification


def _types(session):
    from conduit.models.notification import Notification

    return sorted(session.scalars(select(Notification.type)))


def test_notification_persists_fields_and_is_unread_by_default(session, record_property):
    record_property("wi", "add-notifications#1.1")
    from conduit.models.notification import Notification

    recipient, actor, article = _data(session)
    comment = _new_comment(session, article, actor)
    expected = (recipient.id, actor.id, "comment", article.id, comment.id)
    notification_id = _add(session, recipient, actor, "comment", article, comment).id
    session.expunge_all()

    saved = session.get(Notification, notification_id)

    assert (saved.recipient_id, saved.actor_id, saved.type, saved.article_id, saved.comment_id) == expected
    assert saved.read is False
    assert saved.created_at.tzinfo is not None


@pytest.mark.parametrize("kind", ["follow", "favorite"])
def test_duplicate_follow_or_favorite_notification_is_rejected(session, record_property, kind):
    record_property("wi", "add-notifications#1.1")
    recipient, actor, article = _data(session)
    target = article if kind == "favorite" else None
    _add(session, recipient, actor, kind, target)

    with pytest.raises(IntegrityError):
        _add(session, recipient, actor, kind, target)


def test_different_events_between_same_users_are_all_kept(session, record_property):
    record_property("wi", "add-notifications#1.1")
    from conduit.models.article import Article

    recipient, actor, article = _data(session)
    other = Article(slug="bildirim-diger", title="t", description="d", body="b", tag_list=[], author=recipient)
    session.add(other)
    session.commit()

    _add(session, recipient, actor, "follow")
    _add(session, recipient, actor, "favorite", article)
    _add(session, recipient, actor, "favorite", other)
    _add(session, recipient, actor, "comment", article, _new_comment(session, article, actor))
    _add(session, recipient, actor, "comment", article, _new_comment(session, article, actor))

    assert _types(session) == ["comment", "comment", "favorite", "favorite", "follow"]


def test_deleting_comment_deletes_only_its_notification(session, record_property):
    record_property("wi", "add-notifications#1.1")
    from conduit.models.comment import Comment

    recipient, actor, article = _data(session)
    first = _new_comment(session, article, actor)
    second = _new_comment(session, article, actor)
    _add(session, recipient, actor, "follow")
    _add(session, recipient, actor, "comment", article, first)
    _add(session, recipient, actor, "comment", article, second)

    session.execute(delete(Comment).where(Comment.id == first.id))
    session.commit()

    assert _types(session) == ["comment", "follow"]


def test_deleting_article_deletes_its_notifications(session, record_property):
    record_property("wi", "add-notifications#1.1")
    from conduit.models.article import Article

    recipient, actor, article = _data(session)
    _add(session, recipient, actor, "follow")
    _add(session, recipient, actor, "favorite", article)
    _add(session, recipient, actor, "comment", article, _new_comment(session, article, actor))

    session.execute(delete(Article).where(Article.id == article.id))
    session.commit()

    assert _types(session) == ["follow"]


@pytest.fixture
def scratch() -> Iterator[tuple[str, str]]:
    """Boş, geçici bir schema: `(schema adı, o schema'ya bağlanan veritabanı adresi)`."""
    schema = f"notification_migration_{secrets.token_hex(4)}"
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


def test_migration_creates_empty_notifications_table(scratch, record_property):
    record_property("wi", "add-notifications#1.1")
    schema, url = scratch
    _upgrade(url, BEFORE_NOTIFICATIONS)
    engine = create_engine(url)
    try:
        # Migration'dan önceki bir takip: bunun için bildirim oluşturulmaz.
        with engine.begin() as conn:
            ids = [
                conn.execute(
                    text("INSERT INTO users (username, email, password_hash) VALUES (:n, :e, 'x') RETURNING id"),
                    {"n": name, "e": f"{name}@jake.jake"},
                ).scalar_one()
                for name in ("eski-takipci", "eski-yazar")
            ]
            conn.execute(
                text("INSERT INTO follows (follower_id, followed_id) VALUES (:a, :b)"), {"a": ids[0], "b": ids[1]}
            )

        _upgrade(url, "head")

        inspector = inspect(engine)
        assert inspector.has_table("notifications", schema=schema)
        columns = {column["name"] for column in inspector.get_columns("notifications", schema=schema)}
        assert {
            "id",
            "recipient_id",
            "actor_id",
            "type",
            "article_id",
            "comment_id",
            "created_at",
            "read",
        } <= columns
        with engine.connect() as conn:
            assert conn.execute(text("SELECT count(*) FROM notifications")).scalar_one() == 0
    finally:
        engine.dispose()
