"""Bu hafta konuşulanlar: `GET /api/discussed-articles` sayımı, sırası, süzgeçleri ve cevap biçimi."""
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import delete, update

from conduit.models.article import Article
from conduit.models.comment import Comment

URL = "/api/discussed-articles"
WEEK = timedelta(days=7)


@pytest.fixture(autouse=True)
def no_articles(session):
    """Veritabanında önceden kalan makaleleri (yorumlarıyla) testin transaction'ı içinde kaldırır."""
    session.execute(delete(Article))
    session.commit()


def _register(client, username="jake"):
    user = {"username": username, "email": f"{username}@jake.jake", "password": "jakejake"}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _create(client, headers, title, tags=()):
    article = {"title": title, "description": f"{title} özeti", "body": "b", "tagList": list(tags)}
    response = client.post("/api/articles", headers=headers, json={"article": article})
    assert response.status_code == 201
    return response.json()["article"]["slug"]


def _comment(client, headers, slug, parent=None):
    """Yorum (ya da `parent` yorumuna cevap) yazar ve `id` değerini döner."""
    path = f"/api/articles/{slug}/comments"
    if parent is not None:
        path = f"{path}/{parent}/replies"
    response = client.post(path, headers=headers, json={"comment": {"body": "yorum"}})
    assert response.status_code == 201
    return response.json()["comment"]["id"]


def _comments(client, headers, slug, count):
    return [_comment(client, headers, slug) for _ in range(count)]


def _date_comment(session, comment_id, created_at):
    session.execute(update(Comment).where(Comment.id == comment_id).values(created_at=created_at))
    session.commit()


def _date_article(session, slug, year):
    created_at = datetime(year, 1, 1, tzinfo=UTC)
    session.execute(update(Article).where(Article.slug == slug).values(created_at=created_at))
    session.commit()


def _discussed(client, headers=None):
    response = client.get(URL, headers=headers or {})
    assert response.status_code == 200
    return response.json()["articles"]


def _counts(client, headers=None):
    """Listedeki `(title, commentsCount)` çiftleri, cevaptaki sırayla."""
    return [(article["title"], article["commentsCount"]) for article in _discussed(client, headers)]


def _titles(client, headers=None):
    return [article["title"] for article in _discussed(client, headers)]


# 1.1: sayım, eleme, sıra ve sınır


def test_at_most_five_articles_are_listed_most_commented_first(client, record_property):
    record_property("wi", "add-discussed-articles#1.1")
    author, commenter = _register(client), _register(client, "commenter")
    # Yayın sırası yorum sayısı sırasından farklıdır.
    for title, count in (("C", 4), ("F", 1), ("A", 6), ("E", 2), ("B", 5), ("D", 3)):
        _comments(client, commenter, _create(client, author, title), count)

    assert _counts(client) == [("A", 6), ("B", 5), ("C", 4), ("D", 3), ("E", 2)]


def test_equal_counts_are_ordered_by_created_at_then_id_newest_first(client, session, record_property):
    record_property("wi", "add-discussed-articles#1.1")
    author, commenter = _register(client), _register(client, "commenter")
    # `id` sırası A, B, C'dir; `created_at` sırasında A en yenidir, B ile C eşittir.
    for title, year in (("A", 2003), ("B", 2001), ("C", 2001)):
        slug = _create(client, author, title)
        _date_article(session, slug, year)
        _comment(client, commenter, slug)

    assert _titles(client) == ["A", "C", "B"]


def test_replies_count_and_deleted_or_hidden_comments_do_not(client, record_property):
    record_property("wi", "add-discussed-articles#1.1")
    author, commenter = _register(client), _register(client, "commenter")
    slug = _create(client, author, "Yazı")
    first, deleted, hidden = _comments(client, commenter, slug, 3)
    _comment(client, author, slug, parent=first)
    assert client.delete(f"/api/articles/{slug}/comments/{deleted}", headers=commenter).status_code == 204
    assert client.post(f"/api/articles/{slug}/comments/{hidden}/hide", headers=author).status_code == 200

    # Gizli yorumu görebilen yazı sahibi ve yorum sahibi için de sayı aynıdır.
    for headers in (None, author, commenter):
        assert _counts(client, headers) == [("Yazı", 2)]


def test_drafts_deleted_and_uncounted_articles_are_not_listed(client, session, record_property):
    record_property("wi", "add-discussed-articles#1.1")
    author, commenter = _register(client), _register(client, "commenter")
    slugs = {
        title: _create(client, author, title)
        for title in ("Açık", "Taslak", "Silinen", "Yorumsuz", "Yorumu silinen", "Yorumu gizlenen")
    }
    _comment(client, commenter, slugs["Açık"])
    _comments(client, commenter, slugs["Taslak"], 2)
    _comments(client, commenter, slugs["Silinen"], 2)
    deleted = _comment(client, commenter, slugs["Yorumu silinen"])
    hidden = _comment(client, commenter, slugs["Yorumu gizlenen"])
    # Yayımlanmış yazı API ile taslağa dönmez.
    session.execute(update(Article).where(Article.slug == slugs["Taslak"]).values(draft=True))
    session.commit()
    assert client.delete(f"/api/articles/{slugs['Silinen']}", headers=author).status_code == 204
    path = f"/api/articles/{slugs['Yorumu silinen']}/comments/{deleted}"
    assert client.delete(path, headers=commenter).status_code == 204
    path = f"/api/articles/{slugs['Yorumu gizlenen']}/comments/{hidden}/hide"
    assert client.post(path, headers=author).status_code == 200

    for headers in (None, author):
        assert _counts(client, headers) == [("Açık", 1)]


# 1.2: token sahibinin engelledikleri, sessize aldıkları ve susturdukları


@pytest.mark.parametrize("action", ["block", "mute"])
def test_blocked_and_muted_authors_are_excluded_only_for_the_viewer(client, record_property, action):
    record_property("wi", "add-discussed-articles#1.2")
    author, excluded = _register(client), _register(client, "excluded")
    reader, other = _register(client, "reader"), _register(client, "other")
    _comment(client, other, _create(client, author, "Açık"))
    _comments(client, other, _create(client, excluded, "Elenen"), 2)
    assert client.post(f"/api/profiles/excluded/{action}", headers=reader).status_code == 200

    assert _titles(client, reader) == ["Açık"]
    assert _titles(client, other) == ["Elenen", "Açık"]
    assert _titles(client) == ["Elenen", "Açık"]


def test_muted_tags_exclude_only_other_authors_articles(client, record_property):
    record_property("wi", "add-discussed-articles#1.2")
    author, reader, other = _register(client), _register(client, "reader"), _register(client, "other")
    _comments(client, other, _create(client, author, "Susturulan", tags=["y", "x"]), 3)
    _comments(client, other, _create(client, reader, "Kendi", tags=["x"]), 2)
    _comment(client, other, _create(client, author, "Başka etiket", tags=["xy"]))
    assert client.post("/api/tags/x/mute", headers=reader).status_code == 200

    assert _titles(client, reader) == ["Kendi", "Başka etiket"]
    assert _titles(client, other) == ["Susturulan", "Kendi", "Başka etiket"]
    assert _titles(client) == ["Susturulan", "Kendi", "Başka etiket"]


def test_excluded_articles_do_not_take_a_place_among_the_five(client, record_property):
    record_property("wi", "add-discussed-articles#1.2")
    author, blocked = _register(client), _register(client, "blocked")
    reader, commenter = _register(client, "reader"), _register(client, "commenter")
    _comments(client, commenter, _create(client, blocked, "Engellenen"), 7)
    for title, count in (("A", 6), ("B", 5), ("C", 4), ("D", 3), ("E", 2)):
        _comments(client, commenter, _create(client, author, title), count)
    assert client.post("/api/profiles/blocked/block", headers=reader).status_code == 200

    assert _titles(client, reader) == ["A", "B", "C", "D", "E"]


@pytest.mark.parametrize("authorization", ["Token gecersiz", "Bearer x", "Token"])
def test_invalid_token_is_treated_as_anonymous(client, record_property, authorization):
    record_property("wi", "add-discussed-articles#1.2")
    author, reader = _register(client), _register(client, "reader")
    _comment(client, reader, _create(client, author, "Yazı"))
    assert client.post("/api/profiles/jake/block", headers=reader).status_code == 200

    assert _titles(client, {"Authorization": authorization}) == ["Yazı"]


# 1.3: endpoint ve cevap biçimi


@pytest.mark.parametrize("viewer", ["anonymous", "reader"])
def test_item_is_the_list_item_with_comments_count(client, record_property, viewer):
    record_property("wi", "add-discussed-articles#1.3")
    author, reader = _register(client), _register(client, "reader")
    slug = _create(client, author, "Yazı", tags=["x"])
    _comments(client, reader, slug, 2)
    assert client.post("/api/profiles/jake/follow", headers=reader).status_code == 200
    assert client.post(f"/api/articles/{slug}/favorite", headers=reader).status_code == 200
    assert client.post(f"/api/articles/{slug}/read-later", headers=reader).status_code == 200
    headers = {"anonymous": {}, "reader": reader}[viewer]
    [expected] = client.get("/api/articles", headers=headers).json()["articles"]

    [item] = _discussed(client, headers)

    assert item == {**expected, "commentsCount": 2}
    assert "body" not in item


# 1.4: yedi günlük sınır, boş liste, düzenlenen eski yorum


def test_only_comments_of_the_last_seven_days_are_counted(client, session, record_property):
    record_property("wi", "add-discussed-articles#1.4")
    author, commenter = _register(client), _register(client, "commenter")
    mixed = _create(client, author, "Sınırda")
    inside, outside = _comments(client, commenter, mixed, 2)
    stale = _create(client, author, "Eski yorumlu")
    old = _comment(client, commenter, stale)
    now = datetime.now(UTC)
    _date_comment(session, inside, now - WEEK + timedelta(minutes=1))
    _date_comment(session, outside, now - WEEK - timedelta(minutes=1))
    _date_comment(session, old, now - WEEK - timedelta(minutes=1))

    assert _counts(client) == [("Sınırda", 1)]


def test_new_comment_on_an_old_article_is_counted(client, session, record_property):
    record_property("wi", "add-discussed-articles#1.4")
    author, commenter = _register(client), _register(client, "commenter")
    slug = _create(client, author, "Eski yazı")
    _date_article(session, slug, 2001)
    _comment(client, commenter, slug)

    assert _counts(client) == [("Eski yazı", 1)]


@pytest.mark.parametrize("viewer", ["anonymous", "reader"])
def test_list_is_empty_when_there_is_no_comment(client, record_property, viewer):
    record_property("wi", "add-discussed-articles#1.4")
    author = _register(client)
    _create(client, author, "Yorumsuz")
    headers = {"anonymous": {}, "reader": _register(client, "reader")}[viewer]

    assert _discussed(client, headers) == []


def test_editing_an_old_comment_does_not_count_it_again(client, session, record_property):
    record_property("wi", "add-discussed-articles#1.4")
    author, commenter = _register(client), _register(client, "commenter")
    slug = _create(client, author, "Yazı")
    comment = _comment(client, commenter, slug)
    _date_comment(session, comment, datetime.now(UTC) - timedelta(days=8))
    path = f"/api/articles/{slug}/comments/{comment}"
    response = client.put(path, headers=commenter, json={"comment": {"body": "düzenlendi"}})
    assert response.status_code == 200

    assert _discussed(client) == []
