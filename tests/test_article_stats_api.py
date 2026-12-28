"""Yazarın yazı istatistikleri: `GET /api/user/article-stats`."""
from datetime import datetime, timezone

import pytest
from sqlalchemy import event, update

from conduit.models.article import Article

PATH = "/api/user/article-stats"
EMPTY = {"articles": [], "articlesCount": 0}
TOKEN_MISSING = {"errors": {"token": ["is missing"]}}
TOKEN_INVALID = {"errors": {"token": ["is invalid"]}}
PASSWORD = "jakejake"
FUTURE = "2099-01-15T12:30:00Z"
# Zamanı gelmiş makalenin yayın zamanı; testte yayımlanan her makaleden eskidir.
DUE = datetime(2002, 1, 1, tzinfo=timezone.utc)


def _register(client, username="jake"):
    """Kullanıcıyı kaydeder ve `Authorization` header'ını döner."""
    user = {"username": username, "email": f"{username}@jake.jake", "password": PASSWORD}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _create(client, headers, title="makale", **fields):
    article = {"title": title, "description": "d", "body": "b", **fields}
    response = client.post("/api/articles", headers=headers, json={"article": article})
    assert response.status_code == 201
    return response.json()["article"]["slug"]


def _read(client, slug, headers=None, reader_id=None):
    body = {} if reader_id is None else {"json": {"readerId": reader_id}}
    assert client.post(f"/api/articles/{slug}/reads", headers=headers or {}, **body).status_code == 204


def _favorite(client, slug, headers):
    assert client.post(f"/api/articles/{slug}/favorite", headers=headers).status_code == 200


def _comment(client, slug, headers, parent=None):
    """Yorum ya da `parent` yorumuna cevap ekler; id'sini döner."""
    path = f"/api/articles/{slug}/comments" + ("" if parent is None else f"/{parent}/replies")
    response = client.post(path, headers=headers, json={"comment": {"body": "yorum"}})
    assert response.status_code == 201
    return response.json()["comment"]["id"]


def _hide(client, slug, comment_id, headers):
    assert client.post(f"/api/articles/{slug}/comments/{comment_id}/hide", headers=headers).status_code == 200


def _stats(client, headers, **params):
    response = client.get(PATH, headers=headers, params=params)
    assert response.status_code == 200
    return response.json()


def _titles(body):
    return [article["title"] for article in body["articles"]]


def _item(slug, title, reads=0, favorites=0, comments=0):
    return {
        "slug": slug,
        "title": title,
        "readCount": reads,
        "favoritesCount": favorites,
        "commentsCount": comments,
        # Bu dosyadaki makaleler serisizdir.
        "seriesFollowersCount": None,
    }


def _set_values(session, slug, **values):
    session.execute(update(Article).where(Article.slug == slug).values(**values))
    session.commit()


# 1.1: endpoint


@pytest.mark.parametrize(
    ("headers", "expected"),
    [({}, TOKEN_MISSING), ({"Authorization": "Token not-a-jwt"}, TOKEN_INVALID)],
    ids=["no-token", "bad-token"],
)
def test_token_is_required(client, record_property, headers, expected):
    record_property("wi", "add-article-stats#1.1")

    response = client.get(PATH, headers=headers)

    assert response.status_code == 401
    assert response.json() == expected


def test_user_without_articles_gets_empty_list(client, record_property):
    record_property("wi", "add-article-stats#1.1")
    _create(client, _register(client, "other"))

    assert _stats(client, _register(client)) == EMPTY


def test_only_own_published_and_not_deleted_articles_are_listed(client, record_property):
    record_property("wi", "add-article-stats#1.1")
    writer = _register(client, "writer")
    slug = _create(client, writer, "yayımlanan")
    _create(client, writer, "taslak", draft=True)
    _create(client, writer, "zamanlanan", publishAt=FUTURE)
    deleted = _create(client, writer, "silinen")
    assert client.delete(f"/api/articles/{deleted}", headers=writer).status_code == 204
    _create(client, _register(client, "other"), "başkasının")

    assert _stats(client, writer) == {"articles": [_item(slug, "yayımlanan")], "articlesCount": 1}


def test_list_is_not_paginated(client, record_property):
    record_property("wi", "add-article-stats#1.1")
    writer = _register(client, "writer")
    titles = [f"makale {number}" for number in range(21)]
    for title in titles:
        _create(client, writer, title)

    for params in ({}, {"limit": "1", "offset": "5"}):
        body = _stats(client, writer, **params)

        assert body["articlesCount"] == 21
        assert sorted(_titles(body)) == sorted(titles)


def test_due_scheduled_article_is_published_before_listing(client, session, record_property):
    record_property("wi", "add-article-stats#1.1")
    writer = _register(client, "writer")
    slug = _create(client, writer, "zamanı gelen", publishAt=FUTURE)
    _set_values(session, slug, publish_at=DUE)

    assert _stats(client, writer) == {"articles": [_item(slug, "zamanı gelen")], "articlesCount": 1}


# 1.2: sayılar


def test_counts_are_computed_per_article(client, record_property):
    record_property("wi", "add-article-stats#1.2")
    writer = _register(client, "writer")
    busy = _create(client, writer, "ilgi gören")
    quiet = _create(client, writer, "sessiz")
    first, second = _register(client, "first"), _register(client, "second")
    _read(client, busy, first)
    _read(client, busy, second)
    _read(client, busy, reader_id="browser-1")
    _favorite(client, busy, first)
    _favorite(client, busy, second)
    for headers in (first, second, first, writer):
        _comment(client, busy, headers)
    _comment(client, quiet, first)

    by_slug = {article["slug"]: article for article in _stats(client, writer)["articles"]}

    assert by_slug == {
        busy: _item(busy, "ilgi gören", reads=3, favorites=2, comments=4),
        quiet: _item(quiet, "sessiz", comments=1),
    }


def test_read_and_favorite_counts_follow_existing_rules(client, record_property):
    record_property("wi", "add-article-stats#1.2")
    writer = _register(client, "writer")
    slug = _create(client, writer)
    reader, leaving = _register(client, "reader"), _register(client, "leaving")
    # Aynı okuyucu bir kez sayılır; yazarın okuması sayılmaz, kendi favorisi sayılır.
    _read(client, slug, reader)
    _read(client, slug, reader)
    _read(client, slug, writer)
    _read(client, slug, reader_id="browser-1")
    _read(client, slug, reader_id="browser-1")
    _read(client, slug, leaving)
    _favorite(client, slug, writer)
    _favorite(client, slug, reader)
    _favorite(client, slug, reader)
    _favorite(client, slug, leaving)

    def counts():
        [item] = _stats(client, writer)["articles"]
        return item["readCount"], item["favoritesCount"]

    def existing():
        reads = client.get(f"/api/articles/{slug}/reads", headers=writer).json()["readCount"]
        return reads, client.get(f"/api/articles/{slug}").json()["article"]["favoritesCount"]

    assert counts() == existing() == (3, 3)

    response = client.request("DELETE", "/api/user", headers=leaving, json={"user": {"password": PASSWORD}})
    assert response.status_code == 204

    assert counts() == existing() == (2, 2)


def test_hidden_comments_and_replies_are_not_counted(client, record_property):
    record_property("wi", "add-article-stats#1.2")
    writer = _register(client, "writer")
    slug = _create(client, writer)
    reader = _register(client)
    kept = _comment(client, slug, reader)
    hidden = _comment(client, slug, reader)
    _comment(client, slug, writer, parent=kept)
    hidden_reply = _comment(client, slug, reader, parent=kept)
    _hide(client, slug, hidden, writer)
    _hide(client, slug, hidden_reply, writer)

    [item] = _stats(client, writer)["articles"]

    assert item["commentsCount"] == 2


def test_query_count_does_not_grow_with_article_count(client, connection, record_property):
    record_property("wi", "add-article-stats#1.2")
    writer = _register(client, "writer")
    reader = _register(client)

    def add_article(number):
        slug = _create(client, writer, f"makale {number}")
        _read(client, slug, reader)
        _favorite(client, slug, reader)
        _comment(client, slug, reader)

    def statements_of_listing(expected_count):
        statements = []

        def remember(conn, cursor, statement, parameters, context, executemany):
            statements.append(statement)

        event.listen(connection, "before_cursor_execute", remember)
        try:
            body = _stats(client, writer)
        finally:
            event.remove(connection, "before_cursor_execute", remember)
        assert body["articlesCount"] == expected_count
        return len(statements)

    add_article(0)
    with_one = statements_of_listing(1)
    for number in range(1, 6):
        add_article(number)

    assert statements_of_listing(6) == with_one


# 1.3: sıra


def test_most_read_is_first_and_newer_article_wins_a_tie(client, record_property):
    record_property("wi", "add-article-stats#1.3")
    writer = _register(client, "writer")
    slugs = {title: _create(client, writer, title) for title in ("A", "B", "C", "D")}
    _read(client, slugs["B"], reader_id="browser-1")
    _read(client, slugs["B"], reader_id="browser-2")
    _read(client, slugs["A"], reader_id="browser-1")
    _read(client, slugs["C"], reader_id="browser-1")
    # Favori ve yorum sayısı sırayı etkilemez.
    _favorite(client, slugs["A"], writer)
    _comment(client, slugs["A"], writer)

    assert _titles(_stats(client, writer)) == ["B", "C", "A", "D"]


def test_tie_is_ordered_by_publication_time_not_creation_order(client, session, record_property):
    record_property("wi", "add-article-stats#1.3")
    writer = _register(client, "writer")
    draft = _create(client, writer, "önce yazılan", draft=True)
    _create(client, writer, "arada yayımlanan")
    response = client.put(f"/api/articles/{draft}", headers=writer, json={"article": {"draft": False}})
    assert response.status_code == 200
    scheduled = _create(client, writer, "eski zamanlı", publishAt=FUTURE)
    _set_values(session, scheduled, publish_at=DUE)

    assert _titles(_stats(client, writer)) == ["önce yazılan", "arada yayımlanan", "eski zamanlı"]


def test_order_is_fixed_by_id_when_reads_and_publication_time_are_equal(client, session, record_property):
    record_property("wi", "add-article-stats#1.3")
    writer = _register(client, "writer")
    titles = [f"makale {number}" for number in range(5)]
    slugs = [_create(client, writer, title) for title in titles]
    for slug in slugs:
        _set_values(session, slug, created_at=DUE)

    first = _titles(_stats(client, writer))
    # Güncellenen satırın veritabanındaki fiziksel yeri değişir; sıra buna bağlı olmamalıdır.
    _set_values(session, slugs[2], description="yeni")
    _set_values(session, slugs[0], description="yeni")

    assert first in (titles, titles[::-1])
    assert _titles(_stats(client, writer)) == first
