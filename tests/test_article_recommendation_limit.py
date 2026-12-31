"""Günlük öneri sınırı silmelerden sonra da korunur; gönderen alıcı listesinde bulunmaz."""
import os
import secrets
import subprocess
import sys
from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, make_url, text
from sqlalchemy.orm import Session

from conduit.core.config import database_url
from conduit.core.database import get_session
from conduit.main import app

ROOT = Path(__file__).resolve().parents[1]
PASSWORD = "jakejake"
CHANGE = "fix-recommendation-limit-and-self"
# Sayım tablosundan önceki son revision.
BEFORE_COUNTING = "0048"
LIMIT_REACHED = {"errors": {"recommendation": ["daily limit reached"]}}


def _register(client, username):
    """Kullanıcıyı kaydeder ve `Authorization` header'ını döner."""
    user = {"username": username, "email": f"{username}@jake.jake", "password": PASSWORD}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201, response.text
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _follow(client, headers, username):
    assert client.post(f"/api/profiles/{username}/follow", headers=headers).status_code == 200


def _pair(client):
    """`ali` gönderen, `veli` onun takipçisidir."""
    ali, veli = _register(client, "ali"), _register(client, "veli")
    _follow(client, veli, "ali")
    return ali, veli


def _article(client, headers, title="Makale"):
    article = {"title": title, "description": "d", "body": "b"}
    response = client.post("/api/articles", headers=headers, json={"article": article})
    assert response.status_code == 201, response.text
    return response.json()["article"]["slug"]


def _articles(client, headers, count):
    return [_article(client, headers, f"Makale {number}") for number in range(count)]


def _recommend(client, headers, slug, recipient="veli", **fields):
    payload = {"recommendation": {"recipient": recipient, **fields}}
    return client.post(f"/api/articles/{slug}/recommendations", headers=headers, json=payload)


def _sent(client, headers, slug, recipient="veli"):
    response = _recommend(client, headers, slug, recipient)
    assert response.status_code == 201, response.text


def _purge(client, headers, slug):
    """Makaleyi siler, sonra silinen yazılardan kalıcı olarak da siler."""
    assert client.delete(f"/api/articles/{slug}", headers=headers).status_code == 204
    assert client.delete(f"/api/user/deleted-articles/{slug}", headers=headers).status_code == 204


def _delete_account(client, headers):
    response = client.request("DELETE", "/api/user", headers=headers, json={"user": {"password": PASSWORD}})
    assert response.status_code == 204, response.text


def _assert_limit_reached(response):
    assert response.status_code == 422, response.text
    assert response.json() == LIMIT_REACHED


def _age(connection, duration):
    """Veritabanındaki bütün zamanları `duration` kadar geçmişe alır; test gerçek zamanı beklemez."""
    query = text(
        "SELECT table_name, column_name FROM information_schema.columns "
        "WHERE table_schema = current_schema() AND data_type = 'timestamp with time zone'"
    )
    tables: dict[str, list[str]] = {}
    for table, column in connection.execute(query):
        tables.setdefault(table, []).append(column)
    for table, columns in tables.items():
        changes = ", ".join(f'"{column}" = "{column}" - :duration' for column in columns)
        connection.execute(text(f'UPDATE "{table}" SET {changes}'), {"duration": duration})


def _row_count(connection):
    """Veritabanındaki bütün tabloların toplam satır sayısı."""
    query = text(
        "SELECT table_name FROM information_schema.tables "
        "WHERE table_schema = current_schema() AND table_type = 'BASE TABLE'"
    )
    return sum(
        connection.execute(text(f'SELECT count(*) FROM "{table}"')).scalar_one()
        for table in connection.execute(query).scalars().all()
    )


# 1.1: sayım kaydı gönderenin hesabıyla silinir


def test_sender_account_deletion_leaves_no_recommendation_rows(client, connection, record_property):
    record_property("wi", f"{CHANGE}#1.1")
    veli, author = _register(client, "veli"), _register(client, "yazar")
    slugs = _articles(client, author, 2)
    before = _row_count(connection)
    ali = _register(client, "ali")
    _follow(client, veli, "ali")
    for slug in slugs:
        _sent(client, ali, slug)
    assert _row_count(connection) > before

    _delete_account(client, ali)

    assert _row_count(connection) == before


# 1.2: migration


@pytest.fixture
def scratch() -> Iterator[str]:
    """Boş, geçici bir schema'ya bağlanan veritabanı adresi."""
    schema = f"recommendation_count_migration_{secrets.token_hex(4)}"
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


def _alembic(url: str, command: str, revision: str) -> None:
    result = subprocess.run(
        [sys.executable, "-m", "alembic", command, revision],
        cwd=ROOT,
        env={**os.environ, "DATABASE_URL": url},
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr


def test_migration_counts_standing_recommendations_of_last_24_hours(scratch, record_property):
    record_property("wi", f"{CHANGE}#1.2")
    _alembic(scratch, "upgrade", "head")
    engine = create_engine(scratch)

    def override() -> Iterator[Session]:
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_session] = override
    try:
        with TestClient(app) as client:
            ali, _ = _pair(client)
            slugs = _articles(client, ali, 12)
            for slug in slugs[:10]:
                _sent(client, ali, slug)
            engine.dispose()

            # Eski sürüme dönülür: duran öneriler kalır, sayım kayıtları kalmaz.
            _alembic(scratch, "downgrade", BEFORE_COUNTING)
            with engine.begin() as conn:
                conn.execute(
                    text(
                        "UPDATE article_recommendations SET created_at = created_at - interval '25 hours' "
                        "WHERE article_id = (SELECT id FROM articles WHERE slug = :slug)"
                    ),
                    {"slug": slugs[0]},
                )
            engine.dispose()
            _alembic(scratch, "upgrade", "head")

            _purge(client, ali, slugs[1])
            # Aktarılan dokuz öneri sayılır; 24 saatten eski olan sayılmaz.
            _sent(client, ali, slugs[10])
            _assert_limit_reached(_recommend(client, ali, slugs[11]))
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


# 1.3: sayım kaydı öneriyle birlikte yazılır


def test_rejected_requests_write_no_count_after_article_is_purged(client, record_property):
    record_property("wi", f"{CHANGE}#1.3")
    ali, _ = _pair(client)
    slugs = _articles(client, ali, 11)
    for slug in slugs[:9]:
        _sent(client, ali, slug)
    assert _recommend(client, ali, slugs[0]).status_code == 422
    assert _recommend(client, ali, slugs[9], "yok-7c1e").status_code == 422
    assert _recommend(client, ali, slugs[9], note="a" * 281).status_code == 422
    _purge(client, ali, slugs[0])

    _sent(client, ali, slugs[9])

    _assert_limit_reached(_recommend(client, ali, slugs[10]))


def test_failed_recommendation_writes_no_count(client, connection, record_property):
    record_property("wi", f"{CHANGE}#1.3")
    ali, _ = _pair(client)
    slugs = _articles(client, ali, 11)

    def fail(conn, cursor, statement, parameters, context, executemany):
        if "INSERT INTO NOTIFICATIONS" in statement.upper():
            raise RuntimeError("bildirim yazılamadı")

    # `client` fixture'ının bütün session'ları bu bağlantıyı kullanır.
    event.listen(connection, "before_cursor_execute", fail)
    try:
        with pytest.raises(RuntimeError):
            _recommend(client, ali, slugs[0])
    finally:
        event.remove(connection, "before_cursor_execute", fail)

    for slug in slugs[:10]:
        _sent(client, ali, slug)
    _assert_limit_reached(_recommend(client, ali, slugs[10]))


# 1.4: silmeler sınırı açmaz, 24 saatlik pencere korunur


def test_purged_article_still_counts_for_24_hours(client, connection, record_property):
    record_property("wi", f"{CHANGE}#1.4")
    ali, _ = _pair(client)
    slugs = _articles(client, ali, 11)
    for slug in slugs[:10]:
        _sent(client, ali, slug)
    _purge(client, ali, slugs[0])

    _age(connection, timedelta(hours=23, minutes=59))
    early = _recommend(client, ali, slugs[10])
    _age(connection, timedelta(minutes=2))
    on_time = _recommend(client, ali, slugs[10])

    _assert_limit_reached(early)
    assert on_time.status_code == 201, on_time.text


def test_article_author_account_deletion_keeps_count(client, record_property):
    record_property("wi", f"{CHANGE}#1.4")
    ali, _ = _pair(client)
    author = _register(client, "yazar")
    foreign = _article(client, author, "Başkasının makalesi")
    slugs = _articles(client, ali, 10)
    _sent(client, ali, foreign)
    for slug in slugs[:9]:
        _sent(client, ali, slug)

    _delete_account(client, author)

    _assert_limit_reached(_recommend(client, ali, slugs[9]))


def test_recipient_account_deletion_keeps_count(client, record_property):
    record_property("wi", f"{CHANGE}#1.4")
    ali, veli = _pair(client)
    ayse = _register(client, "ayse")
    _follow(client, ayse, "ali")
    slugs = _articles(client, ali, 10)
    for slug in slugs:
        _sent(client, ali, slug)

    _delete_account(client, veli)

    _assert_limit_reached(_recommend(client, ali, slugs[0], "ayse"))


# 1.5 ve 1.6: gönderen alıcı listesinde bulunmaz


def test_follower_list_excludes_stored_self_follow(client, connection, record_property):
    record_property("wi", f"{CHANGE}#1.5")
    record_property("wi", f"{CHANGE}#1.6")
    ali, _ = _pair(client)
    ayse = _register(client, "ayse")
    _follow(client, ayse, "ali")
    slug = _article(client, ali)
    # API kendini takibi kaydetmez; eski bir kayıt doğrudan veritabanına eklenir.
    connection.execute(
        text(
            "INSERT INTO follows (follower_id, followed_id) "
            "SELECT id, id FROM users WHERE username = 'ali'"
        )
    )

    response = client.get(f"/api/articles/{slug}/recommendations", headers=ali)

    assert response.status_code == 200, response.text
    assert [item["username"] for item in response.json()["followers"]] == ["ayse", "veli"]
