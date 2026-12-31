"""Rastgele makale: `GET /api/random-article` adayları, seçimi ve cevap biçimi."""
from collections import Counter
from datetime import datetime, timezone

import pytest
from sqlalchemy import delete, update

from conduit.models.article import Article

NONE = {"article": None}
FUTURE = "2099-01-15T12:30:00Z"


@pytest.fixture(autouse=True)
def no_articles(session):
    """Veritabanında önceden kalan makaleleri testin transaction'ı içinde kaldırır."""
    session.execute(delete(Article))
    session.commit()


def _register(client, username="jake"):
    user = {"username": username, "email": f"{username}@jake.jake", "password": "jakejake"}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _create(client, headers, title, tags=("x",), **fields):
    article = {"title": title, "description": f"{title} özeti", "body": "b", "tagList": list(tags), **fields}
    response = client.post("/api/articles", headers=headers, json={"article": article})
    assert response.status_code == 201
    return response.json()["article"]["slug"]


def _random(client, headers=None):
    response = client.get("/api/random-article", headers=headers or {})
    assert response.status_code == 200
    return response.json()


def _seen(client, headers=None, times=40):
    """`times` istekte gelen başlıklar. İki adaydan birinin hiç gelmeme olasılığı yok sayılacak kadar küçüktür."""
    return {_random(client, headers)["article"]["title"] for _ in range(times)}


def _read(client, headers, slug):
    assert client.post(f"/api/articles/{slug}/reads", headers=headers).status_code == 204


# 1.1: aday kuralları ve eşit olasılık


def test_every_published_article_can_be_chosen(client, record_property):
    record_property("wi", "add-random-article#1.1")
    author = _register(client)
    for title in ("A", "B", "C"):
        _create(client, author, title)

    assert _seen(client, times=80) == {"A", "B", "C"}


def test_candidates_are_chosen_with_equal_probability(client, record_property):
    record_property("wi", "add-random-article#1.1")
    author = _register(client)
    _create(client, author, "A")
    # Adaylar arasındaki aday olmayan kayıtlar olasılıkları değiştirmemeli.
    for number in range(8):
        _create(client, author, f"Taslak {number}", draft=True)
    _create(client, author, "B")
    _create(client, author, "C")

    counts = Counter(_random(client)["article"]["title"] for _ in range(300))

    assert set(counts) == {"A", "B", "C"}
    # Beklenen 100'er; 50 sınırı ortalamadan yaklaşık 6 standart sapma aşağıdadır.
    assert min(counts.values()) > 50


def test_drafts_scheduled_and_deleted_articles_are_not_chosen(client, record_property):
    record_property("wi", "add-random-article#1.1")
    author, reader = _register(client), _register(client, "reader")
    _create(client, author, "Yayımlanmış")
    _create(client, author, "Taslak", draft=True)
    _create(client, author, "Zamanlanmış", publishAt=FUTURE)
    deleted = _create(client, author, "Silinen")
    assert client.delete(f"/api/articles/{deleted}", headers=author).status_code == 204

    for headers in ({}, reader):
        assert _seen(client, headers) == {"Yayımlanmış"}
    # Yayımlanmış yazı kendisinin olduğu için yazara hiçbir aday kalmaz; taslak, zamanlanmış ve silinen de gelmez.
    assert _random(client, author) == NONE


def test_own_articles_are_not_chosen_for_their_author(client, record_property):
    record_property("wi", "add-random-article#1.1")
    author, reader = _register(client), _register(client, "reader")
    _create(client, author, "Başkasının")
    _create(client, reader, "Kendi")

    assert _seen(client, reader) == {"Başkasının"}
    assert _seen(client) == {"Başkasının", "Kendi"}


def test_read_articles_are_excluded_only_for_their_reader(client, record_property):
    record_property("wi", "add-random-article#1.1")
    author, reader, other = _register(client), _register(client, "reader"), _register(client, "other")
    read = _create(client, author, "Okunan")
    _create(client, author, "Okunmamış")
    _read(client, reader, read)

    assert _seen(client, reader) == {"Okunmamış"}
    assert _seen(client, other) == {"Okunan", "Okunmamış"}
    assert _seen(client) == {"Okunan", "Okunmamış"}


def test_blocked_authors_are_excluded_only_for_the_blocker(client, record_property):
    record_property("wi", "add-random-article#1.1")
    author, blocked = _register(client), _register(client, "blocked")
    reader, other = _register(client, "reader"), _register(client, "other")
    _create(client, author, "Açık")
    _create(client, blocked, "Engellenen")
    assert client.post("/api/profiles/blocked/block", headers=reader).status_code == 200

    assert _seen(client, reader) == {"Açık"}
    assert _seen(client, other) == {"Açık", "Engellenen"}


def test_muted_tags_are_matched_exactly_and_only_for_the_muter(client, record_property):
    record_property("wi", "add-random-article#1.1")
    author, reader, other = _register(client), _register(client, "reader"), _register(client, "other")
    _create(client, author, "Susturulan", tags=["y", "x"])
    _create(client, author, "Büyük harf", tags=["X"])
    _create(client, author, "Uzun etiket", tags=["xy"])
    assert client.post("/api/tags/x/mute", headers=reader).status_code == 200

    assert _seen(client, reader, times=60) == {"Büyük harf", "Uzun etiket"}
    assert _seen(client, other, times=80) == {"Susturulan", "Büyük harf", "Uzun etiket"}


# 1.2: zamanı gelen yazıların yayımlanması


def test_due_scheduled_article_is_published_before_choosing(client, session, record_property):
    record_property("wi", "add-random-article#1.2")
    author = _register(client)
    due = _create(client, author, "Zamanı gelen", publishAt=FUTURE)
    published_at = datetime(2002, 1, 1, tzinfo=timezone.utc)
    session.execute(update(Article).where(Article.slug == due).values(publish_at=published_at))
    session.commit()

    article = _random(client)["article"]

    assert article["slug"] == due
    assert article["draft"] is False
    assert article["publishAt"] is None
    assert datetime.fromisoformat(article["createdAt"]) == published_at


# 1.3: endpoint, isteğe bağlı token ve cevap biçimi


@pytest.mark.parametrize("viewer", ["anonymous", "reader"])
def test_response_is_the_list_item_without_body(client, record_property, viewer):
    record_property("wi", "add-random-article#1.3")
    author, reader = _register(client), _register(client, "reader")
    chosen = _create(client, author, "Seçilen")
    assert client.post("/api/profiles/jake/follow", headers=reader).status_code == 200
    assert client.post(f"/api/articles/{chosen}/favorite", headers=reader).status_code == 200
    assert client.post(f"/api/articles/{chosen}/read-later", headers=reader).status_code == 200
    headers = {"anonymous": {}, "reader": reader}[viewer]
    [expected] = client.get("/api/articles", headers=headers).json()["articles"]

    body = _random(client, headers)

    assert body == {"article": expected}
    assert "body" not in body["article"]


@pytest.mark.parametrize("authorization", ["Token gecersiz", "Bearer x", "Token"])
def test_invalid_token_is_treated_as_anonymous(client, record_property, authorization):
    record_property("wi", "add-random-article#1.3")
    reader = _register(client, "reader")
    _create(client, reader, "Okuyucunun")

    assert _random(client, {"Authorization": authorization})["article"]["title"] == "Okuyucunun"


def test_article_with_slug_random_keeps_its_own_address(client, record_property):
    record_property("wi", "add-random-article#1.3")
    author = _register(client)
    slug = _create(client, author, "random")
    assert slug == "random"

    assert _random(client)["article"]["slug"] == slug
    assert client.get("/api/articles/random").json()["article"]["slug"] == slug


# 1.4: okuma geçmişi, boş sonuç


@pytest.mark.parametrize("history", ["disabled", "cleared"])
def test_read_counts_without_reading_history(client, record_property, history):
    record_property("wi", "add-random-article#1.4")
    author, reader = _register(client), _register(client, "reader")
    read = _create(client, author, "Okunan")
    if history == "disabled":
        assert client.put("/api/user/history", headers=reader, json={"enabled": False}).status_code == 200
        _read(client, reader, read)
    else:
        _read(client, reader, read)
        assert client.delete("/api/user/history", headers=reader).status_code == 204
    assert client.get("/api/user/history", headers=reader).json()["history"] == []

    assert _random(client, reader) == NONE


# 1.5: sessize alınan yazarlar


def test_muted_authors_are_excluded_only_for_the_muter(client, record_property):
    record_property("wi", "add-random-article#1.5")
    author, muted = _register(client), _register(client, "muted")
    reader, other = _register(client, "reader"), _register(client, "other")
    _create(client, author, "Açık")
    _create(client, muted, "Sessize alınan")
    assert client.post("/api/profiles/muted/mute", headers=reader).status_code == 200

    assert _seen(client, reader) == {"Açık"}
    assert _seen(client, other) == {"Açık", "Sessize alınan"}
    assert _seen(client) == {"Açık", "Sessize alınan"}


@pytest.mark.parametrize("viewer", ["anonymous", "reader"])
def test_article_is_null_when_there_is_no_article(client, record_property, viewer):
    record_property("wi", "add-random-article#1.4")
    headers = {"anonymous": {}, "reader": _register(client, "reader")}[viewer]

    assert _random(client, headers) == NONE


def test_article_is_null_when_every_article_is_excluded(client, record_property):
    record_property("wi", "add-random-article#1.4")
    author, blocked, reader = _register(client), _register(client, "blocked"), _register(client, "reader")
    _create(client, reader, "Kendi")
    _create(client, blocked, "Engellenen")
    _create(client, author, "Susturulan", tags=["sessiz"])
    read = _create(client, author, "Okunan")
    _create(client, author, "Taslak", draft=True)
    deleted = _create(client, author, "Silinen")
    assert client.delete(f"/api/articles/{deleted}", headers=author).status_code == 204
    assert client.post("/api/profiles/blocked/block", headers=reader).status_code == 200
    assert client.post("/api/tags/sessiz/mute", headers=reader).status_code == 200
    _read(client, reader, read)

    assert _random(client, reader) == NONE
