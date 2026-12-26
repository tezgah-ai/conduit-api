"""`draft` kolonunun modeli ve migration'ı."""
import os
import secrets
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import Engine, create_engine, inspect, make_url, text

from conduit.core.config import database_url

ROOT = Path(__file__).resolve().parents[1]
# `draft` kolonundan önceki son revision.
BEFORE_DRAFTS = "0005"


@pytest.fixture
def scratch() -> Iterator[tuple[str, str]]:
    """Boş, geçici bir schema: `(schema adı, o schema'ya bağlanan veritabanı adresi)`."""
    schema = f"draft_migration_{secrets.token_hex(4)}"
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


def _insert_articles(engine: Engine, slugs: list[str]) -> None:
    with engine.begin() as conn:
        author_id = conn.execute(
            text(
                "INSERT INTO users (username, email, password_hash) "
                "VALUES ('migration', 'migration@jake.jake', 'x') RETURNING id"
            )
        ).scalar_one()
        for slug in slugs:
            conn.execute(
                text(
                    "INSERT INTO articles "
                    "(slug, title, description, body, tag_list, author_id, created_at, updated_at) "
                    "VALUES (:slug, :slug, 'd', 'b', '{}', :author_id, now(), now())"
                ),
                {"slug": slug, "author_id": author_id},
            )


def test_migration_publishes_existing_articles_and_frees_drafts_slug(scratch, record_property):
    record_property("wi", "add-draft-articles#1.1")
    schema, url = scratch
    _upgrade(url, BEFORE_DRAFTS)
    engine = create_engine(url)
    try:
        _insert_articles(engine, ["drafts", "drafts-tips", "other"])

        _upgrade(url, "head")

        assert "draft" in {column["name"] for column in inspect(engine).get_columns("articles", schema=schema)}
        with engine.connect() as conn:
            rows = conn.execute(text("SELECT title, slug, draft FROM articles")).all()
    finally:
        engine.dispose()

    slugs = {title: slug for title, slug, _ in rows}
    assert [draft for _, _, draft in rows] == [False, False, False]
    assert slugs["drafts"] != "drafts"
    assert len(set(slugs.values())) == 3
    assert (slugs["drafts-tips"], slugs["other"]) == ("drafts-tips", "other")


@pytest.mark.parametrize(("values", "expected"), [({}, False), ({"draft": True}, True)], ids=["default", "draft"])
def test_article_persists_draft_flag(session, record_property, values, expected):
    record_property("wi", "add-draft-articles#1.1")
    from conduit.models.article import Article
    from conduit.models.user import User

    author = User(username="draft-model", email="draft-model@jake.jake", password_hash="x")
    article = Article(
        slug="draft-model-article", title="t", description="d", body="b", tag_list=[], author=author, **values
    )
    session.add(article)
    session.commit()
    article_id = article.id
    session.expunge_all()

    assert session.get(Article, article_id).draft is expected
