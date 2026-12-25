"""Favori endpoint'leri, Article cevaplarındaki favori alanları ve `favorited` süzgeci."""
from datetime import datetime, timezone

import pytest
from sqlalchemy import delete, event, update

from conduit.models.article import Article

BAD_TOKEN = {"Authorization": "Token abc.def.ghi"}
NOT_FOUND = {"errors": {"article": ["not found"]}}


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


def _favorite(client, headers, slug):
    response = client.post(f"/api/articles/{slug}/favorite", headers=headers)
    assert response.status_code == 200
    return response.json()["article"]


def _unfavorite(client, headers, slug):
    response = client.delete(f"/api/articles/{slug}/favorite", headers=headers)
    assert response.status_code == 200
    return response.json()["article"]


def _read(client, slug, headers=None):
    response = client.get(f"/api/articles/{slug}", headers=headers or {})
    assert response.status_code == 200
    return response.json()["article"]


def _list(client, headers=None, **params):
    response = client.get("/api/articles", params=params, headers=headers or {})
    assert response.status_code == 200
    return response.json()


def _titles(body):
    return [article["title"] for article in body["articles"]]


def _state(article):
    return article["favorited"], article["favoritesCount"]


def _set_created_at(session, slug, year):
    created_at = datetime(year, 1, 1, tzinfo=timezone.utc)
    session.execute(update(Article).where(Article.slug == slug).values(created_at=created_at))
    session.commit()


# 1.3: favoriye ekleme ve çıkarma endpoint'leri


def test_favorite_and_unfavorite_return_the_article_and_are_repeatable(client, record_property):
    record_property("wi", "add-favorites#1.3")
    author, reader = _register(client), _register(client, "reader")
    created = _create(client, author, tags=["dragons"])
    slug = created["slug"]

    added = [_favorite(client, reader, slug) for _ in range(2)]
    removed = [_unfavorite(client, reader, slug) for _ in range(2)]

    # `updatedAt` dahil favori alanları dışındaki her şey aynı kalır.
    assert added == [{**created, "favorited": True, "favoritesCount": 1}] * 2
    assert removed == [created] * 2


def test_unfavorite_keeps_other_users_favorites(client, record_property):
    record_property("wi", "add-favorites#1.3")
    author, reader = _register(client), _register(client, "reader")
    slug = _create(client, author)["slug"]
    _favorite(client, author, slug)

    assert _state(_unfavorite(client, reader, slug)) == (False, 1)


@pytest.mark.parametrize("method", ["POST", "DELETE"])
@pytest.mark.parametrize(
    ("headers", "message"),
    [({}, "is missing"), (BAD_TOKEN, "is invalid")],
    ids=["anonymous", "bad-token"],
)
@pytest.mark.parametrize("existing", [True, False], ids=["existing", "missing"])
def test_favorite_requests_check_identity_before_article(
    client, record_property, method, headers, message, existing
):
    record_property("wi", "add-favorites#1.3")
    author = _register(client)
    slug = _create(client, author)["slug"] if existing else "no-such-article"

    response = client.request(method, f"/api/articles/{slug}/favorite", headers=headers)

    assert response.status_code == 401
    assert response.json() == {"errors": {"token": [message]}}


@pytest.mark.parametrize("method", ["POST", "DELETE"])
def test_favorite_requests_for_missing_article_return_404(client, record_property, method):
    record_property("wi", "add-favorites#1.3")
    headers = _register(client)

    response = client.request(method, "/api/articles/no-such-article/favorite", headers=headers)

    assert response.status_code == 404
    assert response.json() == NOT_FOUND


# 1.4: Article cevaplarındaki favori alanları


def test_every_article_response_counts_all_users_and_marks_the_viewer(client, record_property):
    record_property("wi", "add-favorites#1.4")
    author, reader, other = _register(client), _register(client, "reader"), _register(client, "other")
    slug = _create(client, author)["slug"]
    _favorite(client, author, slug)

    assert _state(_favorite(client, reader, slug)) == (True, 2)

    for headers, favorited in [(author, True), (reader, True), (other, False), ({}, False), (BAD_TOKEN, False)]:
        assert _state(_read(client, slug, headers)) == (favorited, 2)
        assert _state(_list(client, headers)["articles"][0]) == (favorited, 2)

    response = client.put(f"/api/articles/{slug}", headers=author, json={"article": {"body": "Yeni"}})

    assert response.status_code == 200
    assert _state(response.json()["article"]) == (True, 2)


def test_list_loads_favorite_fields_without_a_query_per_article(client, connection, record_property):
    record_property("wi", "add-favorites#1.2")
    author, reader = _register(client), _register(client, "reader")
    statements = []

    def count_statement(*args):
        statements.append(args[2])

    def add_favorited_article(title):
        _favorite(client, reader, _create(client, author, title)["slug"])

    def measured_list():
        statements.clear()
        event.listen(connection, "before_cursor_execute", count_statement)
        try:
            body = _list(client, reader)
        finally:
            event.remove(connection, "before_cursor_execute", count_statement)
        return [_state(article) for article in body["articles"]], len(statements)

    add_favorited_article("A")
    one_state, one_count = measured_list()
    add_favorited_article("B")
    add_favorited_article("C")
    three_state, three_count = measured_list()

    assert one_state == [(True, 1)]
    assert three_state == [(True, 1)] * 3
    assert three_count == one_count


# 1.5: `favorited` süzgeci


def test_favorited_filter_orders_by_creation_and_marks_the_viewer(client, session, record_property):
    record_property("wi", "add-favorites#1.5")
    author, reader, other = _register(client), _register(client, "reader"), _register(client, "other")
    slugs = {}
    for title, year in [("A", 2001), ("B", 2002), ("C", 2003)]:
        slugs[title] = _create(client, author, title)["slug"]
        _set_created_at(session, slugs[title], year)
    # Favoriye ekleme sırası listeyi etkilemez.
    _favorite(client, reader, slugs["B"])
    _favorite(client, reader, slugs["A"])
    _favorite(client, other, slugs["A"])

    anonymous = _list(client, favorited="reader")
    viewed = _list(client, other, favorited="reader")

    assert _titles(anonymous) == ["B", "A"]
    assert anonymous["articlesCount"] == 2
    assert [_state(article) for article in anonymous["articles"]] == [(False, 1), (False, 2)]
    assert [_state(article) for article in viewed["articles"]] == [(False, 1), (True, 2)]


@pytest.mark.parametrize(
    "username",
    ["nobody", "author", "Reader", "read", "", "reader\x00"],
    ids=["unknown", "no-favorites", "case", "partial", "empty", "nul"],
)
def test_favorited_filter_without_matching_favorites_is_empty(client, record_property, username):
    record_property("wi", "add-favorites#1.5")
    author, reader = _register(client, "author"), _register(client, "reader")
    _favorite(client, reader, _create(client, author)["slug"])

    assert _list(client, favorited=username) == {"articles": [], "articlesCount": 0}


@pytest.mark.parametrize(
    ("params", "titles", "count"),
    [
        ({"author": "jake"}, ["B", "A"], 2),
        ({"tag": "dragons"}, ["C", "A"], 2),
        ({"tag": "dragons", "author": "jake"}, ["A"], 1),
        ({"limit": 1, "offset": 1}, ["B"], 3),
    ],
    ids=["author", "tag", "tag-and-author", "limit-and-offset"],
)
def test_favorited_filter_combines_with_other_parameters(client, record_property, params, titles, count):
    record_property("wi", "add-favorites#1.5")
    jake, other, reader = _register(client), _register(client, "other"), _register(client, "reader")
    for headers, title, tags in [(jake, "A", ["dragons"]), (jake, "B", []), (other, "C", ["dragons"])]:
        _favorite(client, reader, _create(client, headers, title, tags)["slug"])
    # Favori olmayan makale süzgeçlere uysa da listeye girmez.
    _create(client, jake, "D", tags=["dragons"])

    body = _list(client, favorited="reader", **params)

    assert _titles(body) == titles
    assert body["articlesCount"] == count


# 1.6: akışın tamamı


def test_favorite_list_follows_unfavorite_and_article_delete(client, record_property):
    record_property("wi", "add-favorites#1.6")
    author, reader = _register(client), _register(client, "reader")
    removed, deleted, kept = (_create(client, author, title)["slug"] for title in ("A", "B", "C"))
    for slug in (removed, deleted, kept):
        _favorite(client, reader, slug)

    _unfavorite(client, reader, removed)
    assert client.delete(f"/api/articles/{deleted}", headers=author).status_code == 204

    body = _list(client, favorited="reader")
    assert _titles(body) == ["C"]
    assert body["articlesCount"] == 1
