"""Ana sayfanın makale listesi ve etiket istekleri: cevap süresi, okunan kolonlar, index ve değişmeyen cevaplar.

`client` ve `session` kullanan testler veritabanının `alembic upgrade head` ile hazırlandığını varsayar.
"""
import os
import secrets
import statistics
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine, delete, event, make_url, text, update

from conduit.core.config import database_url
from conduit.models import Base
from conduit.models.article import Article
from conduit.models.user import User

ROOT = Path(__file__).resolve().parents[1]
# Liste index'inden önceki son revision.
BEFORE_INDEX = "0011"
HOME_PAGE = "/api/articles?limit=20&offset=0"


@pytest.fixture(autouse=True)
def no_articles(session):
    """Veritabanında önceden kalan makaleleri testin transaction'ı içinde kaldırır."""
    session.execute(delete(Article))
    session.commit()


@pytest.fixture
def scratch() -> Iterator[str]:
    """Boş, geçici bir schema'ya bağlanan veritabanı adresi."""
    schema = f"home_performance_{secrets.token_hex(4)}"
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


def _register(client, username):
    """Kullanıcıyı kaydeder ve `Authorization` header'ını döner."""
    user = {"username": username, "email": f"{username}@jake.jake", "password": "jakejake"}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _create(client, headers, title, tags=(), draft=False):
    article = {"title": title, "description": "Açıklama", "body": "Gövde", "tagList": list(tags), "draft": draft}
    response = client.post("/api/articles", headers=headers, json={"article": article})
    assert response.status_code == 201
    return response.json()["article"]


@contextmanager
def _queries(connection):
    """Blok içinde çalışan sorgular: `(SQL, parametreler, sonuçtaki kolon adları)`."""
    executed = []

    def collect(conn, cursor, statement, parameters, context, executemany):
        columns = [column[0] for column in cursor.description or []]
        executed.append((statement, parameters, columns))

    event.listen(connection, "after_cursor_execute", collect)
    try:
        yield executed
    finally:
        event.remove(connection, "after_cursor_execute", collect)


def _get(client, connection, url, headers):
    """İsteği gönderir; `(cevap gövdesi, çalışan sorgular)` döner."""
    with _queries(connection) as executed:
        response = client.get(url, headers=headers)
    assert response.status_code == 200
    return response.json(), executed


def _reads_body(executed):
    """Sorgulardan herhangi biri veritabanından makale gövdesini getirdi mi."""
    return any(column.endswith("body") for _, _, columns in executed for column in columns)


def _seed(client, session):
    """1.000 yayımlanmış, etiketli makale; okuyucunun header'ını ve slug'ları (en yeniden eskiye) döner."""
    reader = _register(client, "reader")
    authors = [
        User(username=f"seed{number}", email=f"seed{number}@jake.jake", password_hash="x") for number in range(20)
    ]
    start = datetime(2020, 1, 1, tzinfo=UTC)
    session.add_all(
        Article(
            slug=f"seed-{number}",
            title=f"Makale {number}",
            description="Açıklama",
            body="Gövde metni. " * 500,
            # `common` her makalede, `even` yarısında, `rare-*` onda birinde bulunur.
            tag_list=["common", *(["even"] if number % 2 == 0 else []), f"rare-{number % 10}"],
            author=authors[number % len(authors)],
            created_at=start + timedelta(minutes=number),
            updated_at=start + timedelta(minutes=number),
        )
        for number in range(1000)
    )
    session.commit()
    assert client.post("/api/profiles/seed19/follow", headers=reader).status_code == 200
    assert client.post("/api/articles/seed-999/favorite", headers=reader).status_code == 200
    return reader, [f"seed-{number}" for number in reversed(range(1000))]


def _median_seconds(client, url, headers):
    durations = []
    for _ in range(5):
        started = time.perf_counter()
        response = client.get(url, headers=headers)
        durations.append(time.perf_counter() - started)
        assert response.status_code == 200
    return statistics.median(durations)


def test_home_page_requests_with_thousand_articles_are_fast_without_reading_bodies(
    client, connection, session, record_property
):
    record_property("wi", "speed-up-home-page#1.1")
    reader, _ = _seed(client, session)

    for url, headers in [(HOME_PAGE, {}), (HOME_PAGE, reader), ("/api/tags", {})]:
        assert _median_seconds(client, url, headers) < 0.5, url

    for headers in [{}, reader]:
        _, executed = _get(client, connection, HOME_PAGE, headers)
        assert not _reads_body(executed)


def test_home_page_responses_stay_correct_with_thousand_articles(client, connection, session, record_property):
    record_property("wi", "speed-up-home-page#1.4")
    reader, slugs = _seed(client, session)

    anonymous, anonymous_queries = _get(client, connection, HOME_PAGE, {})
    signed_in, signed_in_queries = _get(client, connection, HOME_PAGE, reader)
    tags, _ = _get(client, connection, "/api/tags", {})

    for body in [anonymous, signed_in]:
        assert [article["slug"] for article in body["articles"]] == slugs[:20]
        assert body["articlesCount"] == 1000
    assert (anonymous["articles"][0]["favorited"], anonymous["articles"][0]["author"]["following"]) == (False, False)
    assert (signed_in["articles"][0]["favorited"], signed_in["articles"][0]["author"]["following"]) == (True, True)
    assert signed_in["articles"][0]["favoritesCount"] == 1
    assert tags == {"tags": ["common", "even", *(f"rare-{number}" for number in range(10))]}
    assert not _reads_body(anonymous_queries)
    assert not _reads_body(signed_in_queries)


@pytest.mark.parametrize("kind", ["global", "tag", "author", "favorited", "feed", "drafts"])
def test_article_lists_do_not_read_body_and_keep_fields_and_order(client, connection, record_property, kind):
    record_property("wi", "speed-up-home-page#1.3")
    reader = _register(client, "reader")
    single_author = kind in ("author", "drafts")
    draft = kind == "drafts"
    writers = [_register(client, name) for name in (["writer1"] if single_author else ["writer1", "writer2", "writer3"])]
    # Taslak listesini yazarı okur.
    viewer = writers[0] if draft else reader
    created = [
        _create(client, writers[number % len(writers)], f"Makale {number}", tags=["dragons"], draft=draft)
        for number in range(3)
    ]
    if not draft:
        for article in created:
            assert client.post(f"/api/articles/{article['slug']}/favorite", headers=reader).status_code == 200
        for number in range(len(writers)):
            response = client.post(f"/api/profiles/writer{number + 1}/follow", headers=reader)
            assert response.status_code == 200
    url = {
        "global": "/api/articles?",
        "tag": "/api/articles?tag=dragons&",
        "author": "/api/articles?author=writer1&",
        "favorited": "/api/articles?favorited=reader&",
        "feed": "/api/articles/feed?",
        "drafts": "/api/articles/drafts?",
    }[kind]
    expected = []
    for article in reversed(created):
        response = client.get(f"/api/articles/{article['slug']}", headers=viewer)
        assert response.status_code == 200
        expected.append({key: value for key, value in response.json()["article"].items() if key != "body"})

    one, one_queries = _get(client, connection, f"{url}limit=1", viewer)
    all_, all_queries = _get(client, connection, f"{url}limit=20", viewer)

    assert one == {"articles": expected[:1], "articlesCount": 3}
    assert all_ == {"articles": expected, "articlesCount": 3}
    # Makale sayısı artınca sorgu sayısı artmaz.
    assert len(all_queries) == len(one_queries)
    assert not _reads_body(one_queries + all_queries)


def _home_page_query(client, connection):
    """Ana sayfa listesinin makaleleri sıralayarak getiren sorgusu: `(SQL, parametreler)`."""
    _, executed = _get(client, connection, HOME_PAGE, {})
    ordered = [
        (statement, parameters)
        for statement, parameters, _ in executed
        if "articles" in statement and "ORDER BY" in statement
    ]
    assert len(ordered) == 1
    return ordered[0]


def _plan_nodes(node):
    yield node["Node Type"]
    for child in node.get("Plans", []):
        yield from _plan_nodes(child)


def _assert_ordered_by_index(engine, statement, parameters):
    """Sorgu, sıralama adımı olmadan bir index'ten okunabilmelidir."""
    with engine.connect() as conn:
        # Tablo küçükken de planner'ın, varsa, sıralamayı karşılayan index'i seçmesi için.
        conn.exec_driver_sql("SET LOCAL enable_seqscan = off")
        conn.exec_driver_sql("SET LOCAL enable_sort = off")
        plan = conn.exec_driver_sql(f"EXPLAIN (FORMAT JSON) {statement}", parameters).scalar_one()
    nodes = list(_plan_nodes(plan[0]["Plan"]))
    assert not [node for node in nodes if "Sort" in node], nodes
    assert [node for node in nodes if "Index" in node], nodes


def _upgrade(url, revision):
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", revision],
        cwd=ROOT,
        env={**os.environ, "DATABASE_URL": url},
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr


def test_model_schema_has_index_for_home_page_order(client, connection, scratch, record_property):
    record_property("wi", "speed-up-home-page#1.2")
    statement, parameters = _home_page_query(client, connection)
    engine = create_engine(scratch)
    try:
        Base.metadata.create_all(engine)

        _assert_ordered_by_index(engine, statement, parameters)
    finally:
        engine.dispose()


def test_migration_adds_index_for_home_page_order_and_keeps_articles(client, connection, scratch, record_property):
    record_property("wi", "speed-up-home-page#1.2")
    statement, parameters = _home_page_query(client, connection)
    _upgrade(scratch, BEFORE_INDEX)
    engine = create_engine(scratch)
    try:
        with engine.begin() as conn:
            author_id = conn.execute(
                text(
                    "INSERT INTO users (username, email, password_hash) "
                    "VALUES ('migration', 'migration@jake.jake', 'x') RETURNING id"
                )
            ).scalar_one()
            conn.execute(
                text(
                    "INSERT INTO articles "
                    "(slug, title, description, body, tag_list, draft, author_id, created_at, updated_at) "
                    "VALUES ('old', 'old', 'd', 'eski gövde', '{}', false, :author_id, now(), now())"
                ),
                {"author_id": author_id},
            )

        _upgrade(scratch, "head")

        with engine.connect() as conn:
            rows = conn.execute(text("SELECT slug, body, draft FROM articles")).all()
        assert [tuple(row) for row in rows] == [("old", "eski gövde", False)]
        _assert_ordered_by_index(engine, statement, parameters)
    finally:
        engine.dispose()


def test_list_response_is_unchanged_and_ties_are_ordered_by_newest_id(
    client, connection, session, record_property
):
    record_property("wi", "speed-up-home-page#1.5")
    writer = _register(client, "writer1")
    first, second, third = (_create(client, writer, title, tags=["b", "a"]) for title in ["A", "B", "C"])
    # İlk iki makalenin zamanı aynıdır; aralarındaki sırayı `id` belirler.
    for article, year in [(first, 2002), (second, 2002), (third, 2001)]:
        moment = datetime(year, 1, 1, tzinfo=UTC)
        session.execute(
            update(Article).where(Article.slug == article["slug"]).values(created_at=moment, updated_at=moment)
        )
    session.commit()

    body, executed = _get(client, connection, HOME_PAGE, {})

    assert body == {
        "articles": [
            {
                "slug": article["slug"],
                "title": article["title"],
                "description": "Açıklama",
                "tagList": ["b", "a"],
                "draft": False,
                "publishAt": None,
                "createdAt": body["articles"][position]["createdAt"],
                "updatedAt": body["articles"][position]["updatedAt"],
                "favorited": False,
                "favoritesCount": 0,
                "author": article["author"],
            }
            for position, article in enumerate([second, first, third])
        ],
        "articlesCount": 3,
    }
    assert [item["createdAt"][:4] for item in body["articles"]] == ["2002", "2002", "2001"]
    assert [item["updatedAt"] for item in body["articles"]] == [item["createdAt"] for item in body["articles"]]
    assert not _reads_body(executed)
