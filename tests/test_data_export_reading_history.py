"""Dışa aktarmadaki `readingHistory` ve `keepReadingHistory` alanları.

Sıra gerçekten commit edilen veriyle doğrulanır: okunma zamanları birbirinden farklıdır.
"""
import secrets
from datetime import datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from conduit.core.database import get_engine
from conduit.main import app


def _register(client, username):
    """Kullanıcıyı kaydeder ve `Authorization` header'ını döner."""
    user = {"username": username, "email": f"{username}@jake.jake", "password": "jakejake"}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _article(client, headers, title):
    article = {"title": title, "description": "d", "body": "b"}
    response = client.post("/api/articles", headers=headers, json={"article": article})
    assert response.status_code == 201
    return {"slug": response.json()["article"]["slug"], "title": title}


def _read(client, headers, article):
    assert client.post(f"/api/articles/{article['slug']}/reads", headers=headers).status_code == 204


def _export(client, headers):
    response = client.get("/api/user/export", headers=headers)
    assert response.status_code == 200
    return response


@pytest.fixture
def committed():
    """Commit edilen veri: yazar, iki okuyucu ve `A`, `B`, `C` makaleleri. Sonda silinir."""
    from conduit.models.article import Article
    from conduit.models.user import User

    suffix = secrets.token_hex(6)
    usernames = [f"{name}-{suffix}" for name in ("writer", "ali", "other")]
    client = TestClient(app)
    try:
        writer, ali, other = (_register(client, username) for username in usernames)
        data = {"client": client, "writer": writer, "ali": ali, "other": other}
        for name in ("A", "B", "C"):
            data[name] = _article(client, writer, f"{suffix} {name}")
        yield data
    finally:
        with get_engine().begin() as conn:
            ids = list(conn.scalars(select(User.id).where(User.username.in_(usernames))))
            conn.execute(delete(Article).where(Article.author_id.in_(ids)))
            conn.execute(delete(User).where(User.id.in_(ids)))


def test_export_has_own_history_newest_first_and_disabled_setting(committed, record_property):
    record_property("wi", "add-reading-history#1.5")
    client, ali = committed["client"], committed["ali"]
    _read(client, ali, committed["A"])
    _read(client, ali, committed["B"])
    _read(client, committed["other"], committed["C"])
    listed = client.get("/api/user/history", headers=ali).json()["history"]
    assert client.put("/api/user/history", headers=ali, json={"enabled": False}).status_code == 200

    response = _export(client, ali)

    exported = response.json()["readingHistory"]
    assert [{"slug": item["slug"], "title": item["title"]} for item in exported] == [committed["B"], committed["A"]]
    assert [set(item) for item in exported] == [{"slug", "title", "readAt"}] * 2
    assert [datetime.fromisoformat(item["readAt"]) for item in exported] == [
        datetime.fromisoformat(item["readAt"]) for item in listed
    ]
    assert response.json()["keepReadingHistory"] is False
    assert committed["C"]["slug"] not in response.text


def test_export_has_no_history_of_a_deleted_article(committed, record_property):
    record_property("wi", "add-reading-history#1.5")
    client, ali = committed["client"], committed["ali"]
    _read(client, ali, committed["A"])
    _read(client, ali, committed["B"])
    deleted = client.delete(f"/api/articles/{committed['A']['slug']}", headers=committed["writer"])
    assert deleted.status_code == 204

    body = _export(client, ali).json()

    assert [item["slug"] for item in body["readingHistory"]] == [committed["B"]["slug"]]
    assert body["keepReadingHistory"] is True


def test_export_history_is_not_paginated(client, record_property):
    record_property("wi", "add-reading-history#1.5")
    writer, reader = _register(client, "writer"), _register(client, "reader")
    slugs = set()
    for number in range(21):
        article = _article(client, writer, f"makale {number}")
        _read(client, reader, article)
        slugs.add(article["slug"])

    exported = _export(client, reader).json()["readingHistory"]

    assert len(exported) == 21
    assert {item["slug"] for item in exported} == slugs
