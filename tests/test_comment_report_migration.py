"""Yorum şikâyeti tablosunun (`CommentReport` modeli) migration'ı, benzersizliği ve silmeyle temizlenmesi."""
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
# Yorum şikâyetlerinden önceki son revision.
BEFORE_COMMENT_REPORTS = "0030"
PASSWORD = "jakejake"


@pytest.fixture
def scratch() -> Iterator[str]:
    """Boş, geçici bir schema'ya bağlanan veritabanı adresi."""
    schema = f"comment_report_migration_{secrets.token_hex(4)}"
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


def test_migration_adds_empty_comment_reports_and_keeps_existing_comments(scratch, record_property):
    record_property("wi", "add-comment-reports#1.1")
    _upgrade(scratch, BEFORE_COMMENT_REPORTS)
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

        from conduit.models.comment_report import CommentReport

        with Session(engine) as session:
            assert session.scalar(select(func.count()).select_from(CommentReport)) == 0
            session.add(CommentReport(user_id=user_id, comment_id=comment_id, reason="insult"))
            session.commit()
            stored = session.execute(select(CommentReport.reason, CommentReport.closed)).one()
            assert tuple(stored) == ("insult", False)
        with engine.connect() as conn:
            rows = conn.execute(text("SELECT body, updated_at = created_at, edited_at IS NULL FROM comments")).all()
    finally:
        engine.dispose()

    assert [tuple(row) for row in rows] == [("eski yorum", True, True)]


def _models(session):
    """İki şikâyet eden, bir yazar ve yazarın iki yorumu; id'lerini döner."""
    from conduit.models.article import Article
    from conduit.models.comment import Comment
    from conduit.models.user import User

    author, reporter, other = (
        User(username=f"report-model-{n}", email=f"report-model-{n}@jake.jake", password_hash="x") for n in (1, 2, 3)
    )
    article = Article(slug="report-model", title="t", description="d", body="b", tag_list=[], author=author)
    first, second = (Comment(body="y", article=article, author=author) for _ in range(2))
    session.add_all([first, second, reporter, other])
    session.commit()
    return reporter.id, other.id, first.id, second.id


def test_user_has_only_one_report_per_comment(session, record_property):
    record_property("wi", "add-comment-reports#1.1")
    from conduit.models.comment_report import CommentReport

    reporter_id, other_id, first_id, second_id = _models(session)
    session.add_all(
        [
            CommentReport(user_id=reporter_id, comment_id=first_id, reason="insult"),
            CommentReport(user_id=reporter_id, comment_id=second_id, reason="insult"),
            CommentReport(user_id=other_id, comment_id=first_id, reason="insult"),
        ]
    )
    session.commit()
    session.expunge_all()

    session.add(CommentReport(user_id=reporter_id, comment_id=first_id, reason="spam"))
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()

    assert session.scalar(select(func.count()).select_from(CommentReport)) == 3


@pytest.mark.parametrize("target", ["comment", "user"])
def test_database_removes_reports_with_their_comment_or_user(session, record_property, target):
    record_property("wi", "add-comment-reports#1.1")
    from conduit.models.comment import Comment
    from conduit.models.comment_report import CommentReport
    from conduit.models.user import User

    reporter_id, _, first_id, _ = _models(session)
    session.add(CommentReport(user_id=reporter_id, comment_id=first_id, reason="insult"))
    session.commit()
    session.expunge_all()

    model, row_id = (Comment, first_id) if target == "comment" else (User, reporter_id)
    session.execute(delete(model).where(model.id == row_id))
    session.commit()

    assert session.scalar(select(func.count()).select_from(CommentReport)) == 0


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


@pytest.mark.parametrize("target", ["comment", "article", "reporter", "commenter", "author"])
def test_deleting_comment_article_or_account_removes_report_rows(client, connection, record_property, target):
    record_property("wi", "add-comment-reports#1.1")
    from conduit.models.comment_report import CommentReport

    headers = {name: _register(client, name) for name in ("author", "commenter", "reporter", "other")}
    slug = _create(client, headers["author"], "silinecek")
    kept_slug = _create(client, headers["other"], "kalan")
    comment = _comment(client, headers["commenter"], slug)
    kept = _comment(client, headers["other"], kept_slug)
    for name, article, comment_id in (
        ("reporter", slug, comment),
        ("other", slug, comment),
        ("reporter", kept_slug, kept),
    ):
        response = client.post(
            f"/api/articles/{article}/comments/{comment_id}/reports",
            headers=headers[name],
            json={"report": {"reason": "spam"}},
        )
        assert response.status_code == 201
    count = select(func.count()).select_from(CommentReport)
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
    # `reporter`: yalnızca `other`ın şikâyeti; ötekiler: yalnızca kalan yorumun şikâyeti.
    assert connection.execute(count).scalar_one() == 1
