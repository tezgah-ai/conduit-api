"""Dışa aktarmadaki okuma listeleri: `lists`.

Sıra testi gerçekten commit edilen veriyle çalışır: her request kendi transaction'ında olur ve
kayıt zamanları, zaman nasıl üretilirse üretilsin, birbirinden farklıdır.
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


def _list(client, headers, name, *articles):
    response = client.post("/api/user/lists", headers=headers, json={"list": {"name": name}})
    assert response.status_code == 201
    list_id = response.json()["list"]["id"]
    for article in articles:
        path = f"/api/user/lists/{list_id}/articles/{article['slug']}"
        assert client.post(path, headers=headers).status_code == 200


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


def test_export_has_own_lists_oldest_first_with_newest_added_article_first(record_property):
    record_property("wi", "add-reading-lists#1.6")
    suffix = secrets.token_hex(6)
    usernames = (f"exp-w-{suffix}", f"exp-r-{suffix}", f"exp-o-{suffix}")
    client = TestClient(app)
    try:
        writer, reader, other = (_register(client, username) for username in usernames)
        a, b, c = (_article(client, writer, f"{suffix} {name}") for name in "ABC")
        _list(client, reader, "Tatil", a, c, b)
        _list(client, other, "Başkasının", a)
        _list(client, reader, "İş")

        exported = _export(client, reader)["lists"]

        assert exported == [{"name": "Tatil", "articles": [b, c, a]}, {"name": "İş", "articles": []}]
    finally:
        _remove_committed(usernames)


def test_export_lists_leave_out_deleted_articles(client, record_property):
    record_property("wi", "add-reading-lists#1.6")
    writer = _register(client, "writer")
    reader = _register(client, "reader")
    gone = _article(client, writer, "silinecek")
    kept = _article(client, writer, "kalan")
    _list(client, reader, "Tatil", gone, kept)
    assert client.delete(f"/api/articles/{gone['slug']}", headers=writer).status_code == 204

    exported = _export(client, reader)["lists"]

    assert exported == [{"name": "Tatil", "articles": [kept]}]


def test_export_list_articles_are_not_paginated(client, record_property):
    record_property("wi", "add-reading-lists#1.6")
    headers = _register(client, "writer")
    articles = [_article(client, headers, f"makale {number}") for number in range(21)]
    _list(client, headers, "Tatil", *articles)

    exported = _export(client, headers)["lists"]

    assert len(exported) == 1
    assert sorted(exported[0]["articles"], key=lambda item: item["slug"]) == sorted(
        articles, key=lambda item: item["slug"]
    )
