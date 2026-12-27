"""Dışa aktarmadaki okuma listesi: `readLaterArticles`.

Sıra testi gerçekten commit edilen veriyle çalışır: her request kendi transaction'ında olur ve
kaydedilme zamanları, zaman nasıl üretilirse üretilsin, birbirinden farklıdır.
"""
import secrets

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


def _save(client, headers, article):
    assert client.post(f"/api/articles/{article['slug']}/read-later", headers=headers).status_code == 200


def _export(client, headers):
    response = client.get("/api/user/export", headers=headers)
    assert response.status_code == 200
    return response.json()


def _remove_committed(usernames):
    from conduit.models.article import Article
    from conduit.models.user import User

    with get_engine().begin() as conn:
        ids = list(conn.scalars(select(User.id).where(User.username.in_(usernames))))
        conn.execute(delete(Article).where(Article.author_id.in_(ids)))
        conn.execute(delete(User).where(User.id.in_(ids)))


def test_export_has_own_read_later_list_newest_saved_first(record_property):
    record_property("wi", "add-data-export#1.6")
    suffix = secrets.token_hex(6)
    usernames = (f"writer-{suffix}", f"reader-{suffix}", f"other-{suffix}")
    client = TestClient(app)
    try:
        writer, reader, other = (_register(client, username) for username in usernames)
        a, b, c, d = (_article(client, writer, f"{suffix} {name}") for name in "ABCD")
        for article in (a, c, b):
            _save(client, reader, article)
        _save(client, other, d)

        exported = _export(client, reader)["readLaterArticles"]

        assert exported == [b, c, a]
    finally:
        _remove_committed(usernames)


def test_export_read_later_list_is_not_paginated(client, record_property):
    record_property("wi", "add-data-export#1.6")
    writer = _register(client, "writer")
    reader = _register(client, "reader")
    saved = [_article(client, writer, f"makale {number}") for number in range(21)]
    for article in saved:
        _save(client, reader, article)

    exported = _export(client, reader)["readLaterArticles"]

    assert sorted(exported, key=lambda item: item["slug"]) == sorted(saved, key=lambda item: item["slug"])
