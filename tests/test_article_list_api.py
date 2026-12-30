"""`GET /api/articles` ve `GET /api/tags` endpoint'leri."""
from datetime import datetime, timezone

import pytest
from sqlalchemy import delete, update

from conduit.models.article import Article

INVALID = ["is invalid"]


@pytest.fixture(autouse=True)
def no_articles(session):
    """Veritabanında önceden kalan makaleleri testin transaction'ı içinde kaldırır."""
    session.execute(delete(Article))
    session.commit()


def _register(client, username="jake"):
    """Kullanıcıyı kaydeder ve `Authorization` header'ını döner."""
    user = {"username": username, "email": f"{username}@jake.jake", "password": "jakejake"}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _create(client, headers, title="Başlık", tags=()):
    article = {"title": title, "description": "Açıklama", "body": "Gövde", "tagList": list(tags)}
    response = client.post("/api/articles", headers=headers, json={"article": article})
    assert response.status_code == 201
    return response.json()["article"]


def _list(client, **params):
    response = client.get("/api/articles", params=params)
    assert response.status_code == 200
    return response.json()


def _titles(body):
    return [article["title"] for article in body["articles"]]


def _tags(client):
    response = client.get("/api/tags")
    assert response.status_code == 200
    return response.json()


def _set_created_at(session, slug, year):
    created_at = datetime(year, 1, 1, tzinfo=timezone.utc)
    session.execute(update(Article).where(Article.slug == slug).values(created_at=created_at))
    session.commit()


# 1.1: makale listesi


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Token abc.def.ghi"}], ids=["anonymous", "bad-token"])
def test_list_without_articles_is_empty_and_needs_no_session(client, record_property, headers):
    record_property("wi", "add-article-list#1.1")

    response = client.get("/api/articles", headers=headers)

    assert response.status_code == 200
    assert response.json() == {"articles": [], "articlesCount": 0}


def test_list_items_match_single_article_without_body(client, record_property):
    record_property("wi", "add-article-list#1.1")
    headers = _register(client)
    profile = {"bio": "I work at statefarm", "image": "https://example.com/jake.png"}
    assert client.put("/api/user", headers=headers, json={"user": profile}).status_code == 200
    created = _create(client, headers, tags=["training", "dragons"])

    body = _list(client)

    expected = {key: value for key, value in created.items() if key not in ("body", "sources", "id")}
    assert body == {"articles": [expected], "articlesCount": 1}


def test_list_orders_by_created_at_newest_first(client, session, record_property):
    record_property("wi", "add-article-list#1.1")
    jake = _register(client)
    other = _register(client, "other")
    for headers, title, year in [(jake, "A", 2003), (other, "B", 2001), (jake, "C", 2002)]:
        _set_created_at(session, _create(client, headers, title)["slug"], year)

    assert _titles(_list(client)) == ["A", "C", "B"]


@pytest.mark.parametrize(
    ("params", "titles", "count"),
    [
        ({"tag": "dragons"}, ["C", "A"], 2),
        ({"author": "jake"}, ["B", "A"], 2),
        ({"tag": "dragons", "author": "jake"}, ["A"], 1),
        ({"tag": "dragon"}, [], 0),
        ({"tag": "Dragons"}, [], 0),
        ({"author": "Jake"}, [], 0),
        ({"author": "nobody"}, [], 0),
    ],
    ids=["tag", "author", "tag-and-author", "partial-tag", "tag-case", "author-case", "unknown-author"],
)
def test_list_filters_by_exact_tag_and_author(client, record_property, params, titles, count):
    record_property("wi", "add-article-list#1.1")
    jake = _register(client)
    other = _register(client, "other")
    _create(client, jake, "A", tags=["training", "dragons"])
    _create(client, jake, "B")
    _create(client, other, "C", tags=["dragons"])

    body = _list(client, **params)

    assert _titles(body) == titles
    assert body["articlesCount"] == count


def test_list_returns_twenty_newest_by_default(client, record_property):
    record_property("wi", "add-article-list#1.1")
    headers = _register(client)
    titles = [f"Makale {number}" for number in range(21)]
    for title in titles:
        _create(client, headers, title)

    body = _list(client)

    assert _titles(body) == titles[:0:-1]
    assert body["articlesCount"] == 21
    assert _titles(_list(client, offset=20)) == titles[:1]
    assert _titles(_list(client, limit=100)) == titles[::-1]


@pytest.mark.parametrize(
    ("params", "titles"),
    [
        ({"limit": 1}, ["C"]),
        ({"offset": 1}, ["B", "A"]),
        ({"limit": 1, "offset": 1}, ["B"]),
        ({"limit": 0}, []),
        ({"offset": 3}, []),
    ],
    ids=["limit", "offset", "limit-and-offset", "zero-limit", "offset-past-end"],
)
def test_list_paginates_and_counts_all_matches(client, record_property, params, titles):
    record_property("wi", "add-article-list#1.1")
    headers = _register(client)
    for title in ["A", "B", "C"]:
        _create(client, headers, title, tags=["dragons"])
    _create(client, _register(client, "other"), "D")

    body = _list(client, tag="dragons", **params)

    assert _titles(body) == titles
    assert body["articlesCount"] == 3


# 1.2: limit ve offset doğrulaması


@pytest.mark.parametrize("field", ["limit", "offset"])
@pytest.mark.parametrize("value", ["-1", "abc", "1.5"])
def test_list_rejects_invalid_pagination_value(client, record_property, field, value):
    record_property("wi", "add-article-list#1.2")

    response = client.get("/api/articles", params={field: value})

    assert response.status_code == 422
    assert response.json() == {"errors": {field: INVALID}}


def test_list_reports_all_invalid_pagination_values(client, record_property):
    record_property("wi", "add-article-list#1.2")

    response = client.get("/api/articles", params={"limit": "-1", "offset": "abc"})

    assert response.status_code == 422
    assert response.json() == {"errors": {"limit": INVALID, "offset": INVALID}}


# 1.3: etiket listesi


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Token abc.def.ghi"}], ids=["anonymous", "bad-token"])
def test_tags_without_articles_is_empty_and_needs_no_session(client, record_property, headers):
    record_property("wi", "add-article-list#1.3")

    response = client.get("/api/tags", headers=headers)

    assert response.status_code == 200
    assert response.json() == {"tags": [], "tagCounts": {}}


def test_tags_are_unique_and_ordered_by_usage_then_name(client, record_property):
    record_property("wi", "add-article-list#1.3")
    headers = _register(client)
    # Ekleme sırası beklenen sıradan farklıdır; tekrar eden etiket makale başına bir kez sayılır.
    _create(client, headers, tags=["d", "d", "d", "c"])
    _create(client, headers, tags=["b", "a"])
    _create(client, headers, tags=["b"])
    _create(client, headers)

    assert _tags(client) == {"tags": ["b", "a", "c", "d"], "tagCounts": {"b": 2, "a": 1, "c": 1, "d": 1}}


def test_tags_follow_article_update_and_delete(client, record_property):
    record_property("wi", "add-article-list#1.3")
    headers = _register(client)
    updated = _create(client, headers, tags=["old"])
    deleted = _create(client, headers, tags=["gone", "kept"])
    _create(client, headers, tags=["kept"])

    response = client.put(
        f"/api/articles/{updated['slug']}", headers=headers, json={"article": {"tagList": ["new"]}}
    )
    assert response.status_code == 200
    assert client.delete(f"/api/articles/{deleted['slug']}", headers=headers).status_code == 204

    assert _tags(client) == {"tags": ["kept", "new"], "tagCounts": {"kept": 1, "new": 1}}
