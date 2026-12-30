"""Okuma listesi: `GET /api/user/read-later`.

Sıra testleri gerçekten commit edilen veriyle çalışır: her request kendi transaction'ında olur ve
kaydedilme zamanları, zaman nasıl üretilirse üretilsin, birbirinden farklıdır.
"""
import secrets

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from conduit.core.database import get_engine
from conduit.main import app

PATH = "/api/user/read-later"


def _register(client, username="jake"):
    """Kullanıcıyı kaydeder ve `Authorization` header'ını döner."""
    user = {"username": username, "email": f"{username}@jake.jake", "password": "jakejake"}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _create(client, headers, title="makale"):
    article = {"title": title, "description": "d", "body": "b"}
    response = client.post("/api/articles", headers=headers, json={"article": article})
    assert response.status_code == 201
    return response.json()["article"]["slug"]


def _save(client, slug, headers):
    assert client.post(f"/api/articles/{slug}/read-later", headers=headers).status_code == 200


def _remove_committed(usernames):
    from conduit.models.article import Article
    from conduit.models.user import User

    with get_engine().begin() as conn:
        ids = list(conn.scalars(select(User.id).where(User.username.in_(usernames))))
        conn.execute(delete(Article).where(Article.author_id.in_(ids)))
        conn.execute(delete(User).where(User.id.in_(ids)))


@pytest.fixture
def committed():
    """Commit edilen veri: bir yazar, bir okuyucu ve sırayla yayımlanan `A`, `B`, `C`. Sonda silinir."""
    suffix = secrets.token_hex(6)
    usernames = (f"writer-{suffix}", f"reader-{suffix}")
    client = TestClient(app)
    try:
        writer = _register(client, usernames[0])
        data = {"client": client, "writer": writer, "reader": _register(client, usernames[1])}
        for name in ("A", "B", "C"):
            data[name] = _create(client, writer, f"{suffix} {name}")
        yield data
    finally:
        _remove_committed(usernames)


def _save_in_order(committed, *names):
    for name in names:
        _save(committed["client"], committed[name], committed["reader"])


def _list(committed, query=""):
    """Listedeki makalelerin adları (`A`, `B`, `C`) ve `articlesCount`."""
    response = committed["client"].get(f"{PATH}{query}", headers=committed["reader"])
    assert response.status_code == 200
    body = response.json()
    return [article["title"].split()[-1] for article in body["articles"]], body["articlesCount"]


def test_list_is_ordered_by_save_time_newest_first(committed, record_property):
    record_property("wi", "add-read-later#1.3")

    _save_in_order(committed, "B", "C", "A")

    assert _list(committed) == (["A", "C", "B"], 3)


def test_saving_again_keeps_the_first_save_time(committed, record_property):
    record_property("wi", "add-read-later#1.2")

    _save_in_order(committed, "A", "B", "A")

    assert _list(committed) == (["B", "A"], 2)


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("?limit=1&offset=1", ["B"]),
        ("?limit=2", ["C", "B"]),
        ("?offset=2", ["A"]),
        ("?offset=3", []),
        ("?limit=0", []),
        ("?limit=99999999999999999999", ["C", "B", "A"]),
    ],
)
def test_list_is_paginated(committed, record_property, query, expected):
    record_property("wi", "add-read-later#1.3")
    _save_in_order(committed, "A", "B", "C")

    assert _list(committed, query) == (expected, 3)


def test_list_items_are_article_summaries(client, record_property):
    record_property("wi", "add-read-later#1.3")
    writer = _register(client, "writer")
    reader = _register(client)
    slug = _create(client, writer)
    assert client.post("/api/profiles/writer/follow", headers=reader).status_code == 200
    assert client.post(f"/api/articles/{slug}/favorite", headers=reader).status_code == 200
    _save(client, slug, reader)
    single = client.get(f"/api/articles/{slug}", headers=reader).json()["article"]
    del single["body"], single["sources"]
    single.pop("id", None)  # `id` yalnızca tek makale cevabındadır

    response = client.get(PATH, headers=reader)

    assert response.status_code == 200
    assert response.json() == {"articles": [{**single, "readLater": True}], "articlesCount": 1}


def test_list_contains_only_own_records(client, record_property):
    record_property("wi", "add-read-later#1.3")
    writer = _register(client, "writer")
    reader = _register(client)
    other = _register(client, "other")
    _save(client, _create(client, writer), reader)

    response = client.get(PATH, headers=other)

    assert response.status_code == 200
    assert response.json() == {"articles": [], "articlesCount": 0}


def test_default_limit_is_twenty(client, record_property):
    record_property("wi", "add-read-later#1.3")
    writer = _register(client, "writer")
    reader = _register(client)
    for number in range(21):
        _save(client, _create(client, writer, f"makale {number}"), reader)

    response = client.get(PATH, headers=reader)

    assert response.status_code == 200
    assert len(response.json()["articles"]) == 20
    assert response.json()["articlesCount"] == 21


def test_deleted_article_leaves_the_list(client, record_property):
    record_property("wi", "add-read-later#1.3")
    writer = _register(client, "writer")
    reader = _register(client)
    slug = _create(client, writer)
    _save(client, slug, reader)

    assert client.delete(f"/api/articles/{slug}", headers=writer).status_code == 204

    response = client.get(PATH, headers=reader)
    assert response.status_code == 200
    assert response.json() == {"articles": [], "articlesCount": 0}


@pytest.mark.parametrize(
    ("query", "errors"),
    [
        ("?limit=-1", {"limit": ["is invalid"]}),
        ("?offset=abc", {"offset": ["is invalid"]}),
        ("?limit=-1&offset=abc", {"limit": ["is invalid"], "offset": ["is invalid"]}),
    ],
)
def test_invalid_pagination_is_rejected(client, record_property, query, errors):
    record_property("wi", "add-read-later#1.3")
    reader = _register(client)

    response = client.get(f"{PATH}{query}", headers=reader)

    assert response.status_code == 422
    assert response.json() == {"errors": errors}


@pytest.mark.parametrize(
    ("headers", "message"),
    [({}, "is missing"), ({"Authorization": "Token abc.def.ghi"}, "is invalid")],
    ids=["no-header", "bad-token"],
)
@pytest.mark.parametrize("query", ["", "?limit=-1"], ids=["valid-query", "invalid-query"])
def test_list_checks_identity_before_pagination(client, record_property, headers, message, query):
    record_property("wi", "add-read-later#1.3")

    response = client.get(f"{PATH}{query}", headers=headers)

    assert response.status_code == 401
    assert response.json() == {"errors": {"token": [message]}}
