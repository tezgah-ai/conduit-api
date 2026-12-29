"""`GET /api/articles` endpoint'inin `period` parametresiyle tarih aralığı süzgeci."""
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import delete, update

from conduit.models.article import Article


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


def _create(client, session, headers, title, age, tags=()):
    """Makaleyi yayımlar ve `createdAt` değerini şimdiden `age` kadar geriye çeker."""
    article = {"title": title, "description": "Açıklama", "body": "Gövde", "tagList": list(tags)}
    response = client.post("/api/articles", headers=headers, json={"article": article})
    assert response.status_code == 201
    slug = response.json()["article"]["slug"]
    created_at = datetime.now(timezone.utc) - age
    session.execute(update(Article).where(Article.slug == slug).values(created_at=created_at))
    session.commit()
    return slug


def _favorite(client, headers, slug):
    assert client.post(f"/api/articles/{slug}/favorite", headers=headers).status_code == 200


def _list(client, **params):
    response = client.get("/api/articles", params=params)
    assert response.status_code == 200
    return response.json()


def _titles(body):
    return [article["title"] for article in body["articles"]]


# 1.1: süzgecin diğer parametrelerle birlikte uygulanması


@pytest.mark.parametrize(
    ("params", "titles", "count"),
    [
        ({}, ["B", "A", "C"], 3),
        ({"limit": 1}, ["B"], 3),
        ({"limit": 1, "offset": 1}, ["A"], 3),
        ({"offset": 3}, [], 3),
    ],
    ids=["all", "first-page", "second-page", "offset-past-end"],
)
def test_period_applies_with_favorites_order_and_pagination(client, session, record_property, params, titles, count):
    record_property("wi", "add-search-filters#1.1")
    jake = _register(client)
    fan = _register(client, "fan")
    _create(client, session, jake, "A", timedelta(days=1))
    second = _create(client, session, jake, "B", timedelta(days=2))
    _create(client, session, jake, "C", timedelta(days=3))
    old = _create(client, session, jake, "D", timedelta(days=40))
    _favorite(client, fan, second)
    # Aralık dışındaki makale en çok beğenilendir; yine de dönmez ve sayılmaz.
    _favorite(client, fan, old)
    _favorite(client, jake, old)

    body = _list(client, period="week", sort="favorites", **params)

    assert _titles(body) == titles
    assert body["articlesCount"] == count


@pytest.mark.parametrize(
    "params",
    [{"q": "zebra"}, {"tag": "dragons"}, {"author": "jake"}, {"favorited": "fan"}],
    ids=["q", "tag", "author", "favorited"],
)
def test_period_applies_with_other_filters(client, session, record_property, params):
    record_property("wi", "add-search-filters#1.1")
    jake = _register(client)
    other = _register(client, "other")
    fan = _register(client, "fan")
    recent = _create(client, session, jake, "zebra recent", timedelta(days=1), tags=["dragons"])
    old = _create(client, session, jake, "zebra old", timedelta(days=40), tags=["dragons"])
    _create(client, session, other, "Unmatched", timedelta(days=1))
    _favorite(client, fan, recent)
    _favorite(client, fan, old)

    body = _list(client, period="month", **params)

    assert _titles(body) == ["zebra recent"]
    assert body["articlesCount"] == 1


# 1.2: aralık sınırları ve tanınmayan değer


@pytest.mark.parametrize(("period", "days"), [("week", 7), ("month", 30), ("year", 365)])
def test_period_keeps_only_articles_created_within_its_days(client, session, record_property, period, days):
    record_property("wi", "add-search-filters#1.2")
    jake = _register(client)
    margin = timedelta(hours=1)
    _create(client, session, jake, "Outside", timedelta(days=days) + margin)
    _create(client, session, jake, "Inside", timedelta(days=days) - margin)
    _create(client, session, jake, "New", timedelta())

    body = _list(client, period=period)

    assert _titles(body) == ["New", "Inside"]
    assert body["articlesCount"] == 2


@pytest.mark.parametrize(
    "period",
    ["abc", "", "Week", "7", "\x00"],
    ids=["unknown-word", "empty", "uppercase", "number", "nul"],
)
def test_unrecognized_period_is_ignored(client, session, record_property, period):
    record_property("wi", "add-search-filters#1.2")
    jake = _register(client)
    _create(client, session, jake, "Old", timedelta(days=1000))
    _create(client, session, jake, "New", timedelta())

    body = _list(client, period=period)

    assert _titles(body) == ["New", "Old"]
    assert body["articlesCount"] == 2
