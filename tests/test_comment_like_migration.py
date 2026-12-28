"""Yorum beğenisi tablosunun (`CommentLike` modeli) migration'ı, benzersizliği ve silmeyle temizlenmesi."""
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
# Yorum beğenilerinden önceki son revision.
BEFORE_COMMENT_LIKES = "0023"
PASSWORD = "jakejake"


@pytest.fixture
def scratch() -> Iterator[str]:
    """Boş, geçici bir schema'ya bağlanan veritabanı adresi."""
    schema = f"comment_like_migration_{secrets.token_hex(4)}"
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


def test_migration_adds_empty_comment_likes_and_keeps_existing_comments(scratch, record_property):
    record_property("wi", "add-comment-likes#1.1")
    _upgrade(scratch, BEFORE_COMMENT_LIKES)
    engine = create_engine(scratch)
    try:
        with engine.begin() as conn:
            user_id = conn.execute(
                text(
                    "INSERT INTO users (username, email, password_hash) "
                    "VALUES ('migration', 'migration@jake.jake', 'x') RETURNING id"
                )
            ).scalar_one()
            article_id = conn.execute(
                text(
                    "INSERT INTO articles "
                    "(slug, title, description, body, tag_list, draft, author_id, created_at, updated_at) "
                    "VALUES ('old', 'old', 'd', 'b', '{}', false, :user_id, now(), now()) RETURNING id"
                ),
                {"user_id": user_id},
            ).scalar_one()
            comment_id = conn.execute(
                text(
                    "INSERT INTO comments (body, article_id, author_id, created_at, updated_at) "
                    "VALUES ('eski yorum', :article_id, :user_id, now(), now()) RETURNING id"
                ),
                {"article_id": article_id, "user_id": user_id},
            ).scalar_one()

        _upgrade(scratch, "head")

        from conduit.models.comment_like import CommentLike

        with Session(engine) as session:
            assert session.scalar(select(func.count()).select_from(CommentLike)) == 0
            session.add(CommentLike(user_id=user_id, comment_id=comment_id))
            session.commit()
            assert session.scalar(select(func.count()).select_from(CommentLike)) == 1
        with engine.connect() as conn:
            rows = conn.execute(text("SELECT body, updated_at = created_at, edited_at IS NULL FROM comments")).all()
    finally:
        engine.dispose()

    assert [tuple(row) for row in rows] == [("eski yorum", True, True)]


def _models(session):
    """İki beğenen, bir yazar ve yazarın iki yorumu; id'lerini döner."""
    from conduit.models.article import Article
    from conduit.models.comment import Comment
    from conduit.models.user import User

    author, liker, other = (
        User(username=f"like-model-{n}", email=f"like-model-{n}@jake.jake", password_hash="x") for n in (1, 2, 3)
    )
    article = Article(slug="like-model", title="t", description="d", body="b", tag_list=[], author=author)
    first, second = (Comment(body="y", article=article, author=author) for _ in range(2))
    session.add_all([first, second, liker, other])
    session.commit()
    return liker.id, other.id, first.id, second.id


def test_user_has_only_one_like_per_comment(session, record_property):
    record_property("wi", "add-comment-likes#1.1")
    from conduit.models.comment_like import CommentLike

    liker_id, other_id, first_id, second_id = _models(session)
    session.add_all(
        [
            CommentLike(user_id=liker_id, comment_id=first_id),
            CommentLike(user_id=liker_id, comment_id=second_id),
            CommentLike(user_id=other_id, comment_id=first_id),
        ]
    )
    session.commit()
    session.expunge_all()

    session.add(CommentLike(user_id=liker_id, comment_id=first_id))
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()

    assert session.scalar(select(func.count()).select_from(CommentLike)) == 3


@pytest.mark.parametrize("target", ["comment", "user"])
def test_database_removes_likes_with_their_comment_or_user(session, record_property, target):
    record_property("wi", "add-comment-likes#1.1")
    from conduit.models.comment import Comment
    from conduit.models.comment_like import CommentLike
    from conduit.models.user import User

    liker_id, _, first_id, _ = _models(session)
    session.add(CommentLike(user_id=liker_id, comment_id=first_id))
    session.commit()
    session.expunge_all()

    model, row_id = (Comment, first_id) if target == "comment" else (User, liker_id)
    session.execute(delete(model).where(model.id == row_id))
    session.commit()

    assert session.scalar(select(func.count()).select_from(CommentLike)) == 0


def _register(client, username):
    user = {"username": username, "email": f"{username}@jake.jake", "password": PASSWORD}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _create(client, headers, title):
    article = {"title": title, "description": "d", "body": "b"}
    response = client.post("/api/articles", headers=headers, json={"article": article})
    assert response.status_code == 201
    return response.json()["article"]["slug"]


def _comment(client, headers, slug):
    response = client.post(f"/api/articles/{slug}/comments", headers=headers, json={"comment": {"body": "yorum"}})
    assert response.status_code == 201
    return response.json()["comment"]["id"]


@pytest.mark.parametrize("target", ["comment", "article", "liker", "commenter", "author"])
def test_deleting_comment_article_or_account_removes_like_rows(client, connection, record_property, target):
    record_property("wi", "add-comment-likes#1.1")
    from conduit.models.comment_like import CommentLike

    headers = {name: _register(client, name) for name in ("author", "commenter", "liker", "other")}
    slug = _create(client, headers["author"], "silinecek")
    kept_slug = _create(client, headers["other"], "kalan")
    comment = _comment(client, headers["commenter"], slug)
    kept = _comment(client, headers["other"], kept_slug)
    for name, article, comment_id in (
        ("liker", slug, comment),
        ("other", slug, comment),
        ("liker", kept_slug, kept),
    ):
        response = client.post(f"/api/articles/{article}/comments/{comment_id}/like", headers=headers[name])
        assert response.status_code == 200
    count = select(func.count()).select_from(CommentLike)
    assert connection.execute(count).scalar_one() == 3

    if target == "comment":
        response = client.delete(f"/api/articles/{slug}/comments/{comment}", headers=headers["commenter"])
    elif target == "article":
        assert client.delete(f"/api/articles/{slug}", headers=headers["author"]).status_code == 204
        # Bağlı kayıtlar ancak kalıcı silmede silinir.
        response = client.delete(f"/api/user/deleted-articles/{slug}", headers=headers["author"])
    else:
        response = client.request("DELETE", "/api/user", headers=headers[target], json={"user": {"password": PASSWORD}})

    assert response.status_code == 204
    # `liker`: yalnızca `other`ın beğenisi; ötekiler: yalnızca kalan yorumun beğenisi.
    assert connection.execute(count).scalar_one() == 1
