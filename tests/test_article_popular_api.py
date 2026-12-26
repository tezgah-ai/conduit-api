"""`GET /api/articles?sort=favorites`: beğeni sayısına göre sıralı makale listesi."""
from datetime import datetime, timezone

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


def _create(client, session, headers, title, year, tags=(), draft=False):
    """Makaleyi oluşturur; `created_at` değerini `year` yılının ilk anına sabitler."""
    article = {"title": title, "description": "Açıklama", "body": "Gövde", "tagList": list(tags), "draft": draft}
    response = client.post("/api/articles", headers=headers, json={"article": article})
    assert response.status_code == 201
    slug = response.json()["article"]["slug"]
    created_at = datetime(year, 1, 1, tzinfo=timezone.utc)
    session.execute(update(Article).where(Article.slug == slug).values(created_at=created_at))
    session.commit()
    return slug


def _favorite(client, slug, *fans):
    for headers in fans:
        assert client.post(f"/api/articles/{slug}/favorite", headers=headers).status_code == 200


def _list(client, headers=None, **params):
    response = client.get("/api/articles", params=params, headers=headers)
    assert response.status_code == 200
    return response.json()


def _titles(body):
    return [article["title"] for article in body["articles"]]


def _filterable_articles(client, session):
    """En yeniden eskiye `D`, `C`, `B`, `A`; beğeniye göre `A` (2), `D` (1), `C` (0), `B` (0)."""
    jake = _register(client)
    other = _register(client, "other")
    fan1 = _register(client, "fan1")
    fan2 = _register(client, "fan2")
    a = _create(client, session, jake, "A", 2001, tags=["dragons"])
    _create(client, session, jake, "B", 2002, tags=["dragons"])
    _create(client, session, jake, "C", 2003)
    d = _create(client, session, other, "D", 2004, tags=["dragons"])
    _favorite(client, a, fan1, fan2)
    _favorite(client, d, fan1)


# 1.1: `sort` parametresi


def test_sort_favorites_puts_most_favorited_first(client, session, record_property):
    record_property("wi", "add-popular-feed#1.1")
    jake = _register(client)
    fan1 = _register(client, "fan1")
    fan2 = _register(client, "fan2")
    a = _create(client, session, jake, "A", 2001)
    b = _create(client, session, jake, "B", 2002)
    _create(client, session, jake, "C", 2003)
    _favorite(client, a, fan1)
    _favorite(client, b, fan1, fan2)

    body = _list(client, sort="favorites")

    assert _titles(body) == ["B", "A", "C"]
    assert [article["favoritesCount"] for article in body["articles"]] == [2, 1, 0]
    assert body["articlesCount"] == 3


def test_sort_favorites_is_the_same_for_a_signed_in_viewer(client, session, record_property):
    record_property("wi", "add-popular-feed#1.1")
    jake = _register(client)
    fan = _register(client, "fan")
    a = _create(client, session, jake, "A", 2001)
    _create(client, session, jake, "B", 2002)
    _favorite(client, a, fan)

    body = _list(client, headers=fan, sort="favorites")

    assert _titles(body) == ["A", "B"]
    assert [article["favorited"] for article in body["articles"]] == [True, False]


@pytest.mark.parametrize(
    "value",
    ["abc", "Favorites", "FAVORITES", "favorites ", "favorite", ""],
    ids=["unknown", "capitalized", "upper-case", "trailing-space", "singular", "empty"],
)
def test_only_exact_favorites_value_changes_the_order(client, session, record_property, value):
    record_property("wi", "add-popular-feed#1.1")
    jake = _register(client)
    a = _create(client, session, jake, "A", 2001)
    _create(client, session, jake, "B", 2002)
    _favorite(client, a, _register(client, "fan"))

    assert _titles(_list(client, sort="favorites")) == ["A", "B"]
    assert _titles(_list(client, sort=value)) == ["B", "A"]


# 1.2: sıralama sorgusu


def test_equal_favorites_are_ordered_by_created_at_newest_first(client, session, record_property):
    record_property("wi", "add-popular-feed#1.2")
    jake = _register(client)
    fan = _register(client, "fan")
    # Oluşturma (`id`) sırası `created_at` sırasının tersidir.
    a = _create(client, session, jake, "A", 2002)
    b = _create(client, session, jake, "B", 2001)
    _create(client, session, jake, "C", 2004)
    _create(client, session, jake, "D", 2003)
    _favorite(client, a, fan)
    _favorite(client, b, fan)

    assert _titles(_list(client, sort="favorites")) == ["A", "B", "C", "D"]


def test_equal_favorites_and_created_at_are_ordered_by_id_descending(client, session, record_property):
    record_property("wi", "add-popular-feed#1.2")
    jake = _register(client)
    fan = _register(client, "fan")
    a = _create(client, session, jake, "A", 2001)
    _create(client, session, jake, "B", 2001)
    c = _create(client, session, jake, "C", 2001)
    _create(client, session, jake, "D", 2001)
    _favorite(client, a, fan)
    _favorite(client, c, fan)

    assert _titles(_list(client, sort="favorites")) == ["C", "A", "D", "B"]


def test_sort_favorites_excludes_drafts_even_for_their_author(client, session, record_property):
    record_property("wi", "add-popular-feed#1.2")
    jake = _register(client)
    a = _create(client, session, jake, "A", 2001)
    _create(client, session, jake, "B", 2002)
    _create(client, session, jake, "Taslak", 2003, draft=True)
    _favorite(client, a, _register(client, "fan"))

    body = _list(client, headers=jake, sort="favorites")

    assert _titles(body) == ["A", "B"]
    assert body["articlesCount"] == 2


@pytest.mark.parametrize(
    ("params", "titles"),
    [
        ({"tag": "dragons"}, ["A", "D", "B"]),
        ({"author": "jake"}, ["A", "C", "B"]),
        # Sıra, süzgeçteki kullanıcının değil bütün kullanıcıların favori sayısına göredir.
        ({"favorited": "fan1"}, ["A", "D"]),
        ({"tag": "dragons", "author": "jake"}, ["A", "B"]),
    ],
    ids=["tag", "author", "favorited", "tag-and-author"],
)
def test_sort_favorites_applies_filters(client, session, record_property, params, titles):
    record_property("wi", "add-popular-feed#1.2")
    _filterable_articles(client, session)

    body = _list(client, sort="favorites", **params)

    assert _titles(body) == titles
    assert body["articlesCount"] == len(titles)


# 1.3: sayfalama


@pytest.mark.parametrize(
    ("params", "titles"),
    [
        ({"limit": 1}, ["A"]),
        ({"offset": 1}, ["D", "C", "B"]),
        ({"limit": 2, "offset": 1}, ["D", "C"]),
    ],
    ids=["limit", "offset", "limit-and-offset"],
)
def test_sort_favorites_paginates_after_sorting(client, session, record_property, params, titles):
    record_property("wi", "add-popular-feed#1.3")
    _filterable_articles(client, session)

    body = _list(client, sort="favorites", **params)

    assert _titles(body) == titles
    assert body["articlesCount"] == 4


def test_sort_favorites_keeps_default_limit_of_twenty(client, session, record_property):
    record_property("wi", "add-popular-feed#1.3")
    jake = _register(client)
    titles = [f"Makale {number}" for number in range(21)]
    slugs = [_create(client, session, jake, title, 2001 + number) for number, title in enumerate(titles)]
    _favorite(client, slugs[0], _register(client, "fan"))

    body = _list(client, sort="favorites")

    # En eski makale tek favorili olduğu için başa geçer; kalanlar en yeniden eskiye gelir.
    assert _titles(body) == [titles[0], *titles[:1:-1]]
    assert body["articlesCount"] == 21
