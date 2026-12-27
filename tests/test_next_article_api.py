"""Sıradaki makale: `GET /api/articles/:slug/next` seçimi, cevap biçimi ve hataları."""
from datetime import datetime, timezone

import pytest
from sqlalchemy import delete, update

from conduit.models.article import Article

NOT_FOUND = {"errors": {"article": ["not found"]}}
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


def _rename(client, headers, slug, title):
    response = client.put(f"/api/articles/{slug}", headers=headers, json={"article": {"title": title}})
    assert response.status_code == 200
    renamed = response.json()["article"]["slug"]
    assert renamed != slug
    return renamed


def _next(client, slug, headers=None, **params):
    response = client.get(f"/api/articles/{slug}/next", headers=headers or {}, params=params)
    assert response.status_code == 200
    return response.json()


def _next_title(client, slug, headers=None, **params):
    return _next(client, slug, headers, **params)["article"]["title"]


def _set_values(session, slug, **values):
    session.execute(update(Article).where(Article.slug == slug).values(**values))
    session.commit()


def _year(year):
    return datetime(year, 1, 1, tzinfo=timezone.utc)


# 1.1: makalenin bulunması ve aday seçimi


def test_newest_older_article_with_a_shared_tag_is_chosen(client, record_property):
    record_property("wi", "add-next-article#1.1")
    author = _register(client)
    _create(client, author, "İki ortak", tags=["x", "y"])
    _create(client, author, "Tek ortak", tags=["y"])
    # Etiket birebir karşılaştırılır.
    _create(client, author, "Büyük harf", tags=["X"])
    _create(client, author, "Uzun etiket", tags=["xy"])
    current = _create(client, author, "Okunan", tags=["x", "y"])
    _create(client, author, "Daha yeni", tags=["x"])

    assert _next_title(client, current) == "Tek ortak"


def test_age_is_decided_by_publish_time_not_by_id(client, session, record_property):
    record_property("wi", "add-next-article#1.1")
    author = _register(client)
    slugs = {title: _create(client, author, title) for title in ("A", "B", "C")}
    for title, year in [("A", 2003), ("B", 2002), ("C", 2001)]:
        _set_values(session, slugs[title], created_at=_year(year))

    assert _next_title(client, slugs["A"]) == "B"
    assert _next_title(client, slugs["B"]) == "C"
    # Daha eskisi kalmayınca en yenisi.
    assert _next_title(client, slugs["C"]) == "A"


def test_drafts_are_not_chosen_even_for_their_author(client, record_property):
    record_property("wi", "add-next-article#1.1")
    author, writer = _register(client), _register(client, "writer")
    _create(client, author, "Yayımlanmış")
    _create(client, writer, "Taslak", draft=True)
    _create(client, writer, "Zamanlanmış", publishAt=FUTURE)
    current = _create(client, author, "Okunan")

    assert _next_title(client, current) == "Yayımlanmış"
    assert _next_title(client, current, writer) == "Yayımlanmış"


@pytest.mark.parametrize("kind", ["unknown", "draft", "scheduled", "nul"])
def test_next_of_missing_or_unpublished_article_is_not_found(client, record_property, kind):
    record_property("wi", "add-next-article#1.1")
    author = _register(client)
    _create(client, author, "Yayımlanmış")
    if kind == "draft":
        slug = _create(client, author, "Taslak", draft=True)
    elif kind == "scheduled":
        slug = _create(client, author, "Zamanlanmış", publishAt=FUTURE)
    else:
        slug = {"unknown": "no-such-article", "nul": "a%00b"}[kind]

    for headers in ({}, author):
        response = client.get(f"/api/articles/{slug}/next", headers=headers)

        assert response.status_code == 404
        assert response.json() == NOT_FOUND


# 1.2: cevap biçimi, isteğe bağlı token ve `previous`


@pytest.mark.parametrize("viewer", ["anonymous", "reader"])
def test_response_is_the_list_item_without_body(client, record_property, viewer):
    record_property("wi", "add-next-article#1.2")
    author, reader, fan = _register(client), _register(client, "reader"), _register(client, "fan")
    chosen = _create(client, author, "Seçilen")
    current = _create(client, author, "Okunan")
    assert client.post("/api/profiles/jake/follow", headers=reader).status_code == 200
    for headers in (reader, fan):
        assert client.post(f"/api/articles/{chosen}/favorite", headers=headers).status_code == 200
    assert client.post(f"/api/articles/{chosen}/read-later", headers=reader).status_code == 200
    assert client.post(f"/api/articles/{chosen}/pin", headers=author).status_code == 200
    headers = {"anonymous": {}, "reader": reader}[viewer]
    listed = client.get("/api/articles", headers=headers).json()["articles"]
    expected = next(article for article in listed if article["slug"] == chosen)

    body = _next(client, current, headers)

    assert body == {"article": expected}
    assert "body" not in body["article"]


def test_previous_accepts_current_and_old_slug(client, record_property):
    record_property("wi", "add-next-article#1.2")
    author = _register(client)
    _create(client, author, "A")
    old = _create(client, author, "B")
    current = _create(client, author, "Okunan")
    new = _rename(client, author, old, "B yeni")

    assert _next_title(client, current) == "B yeni"
    assert _next_title(client, current, previous=new) == "A"
    assert _next_title(client, current, previous=old) == "A"


@pytest.mark.parametrize("previous", ["", "no-such-article"], ids=["empty", "unknown"])
def test_unrecognized_previous_is_ignored(client, record_property, previous):
    record_property("wi", "add-next-article#1.2")
    author = _register(client)
    _create(client, author, "A")
    current = _create(client, author, "Okunan")

    assert _next_title(client, current, previous=previous) == "A"


# 1.3: aday kalmayınca `null`


def test_article_is_null_when_there_is_no_other_published_article(client, record_property):
    record_property("wi", "add-next-article#1.3")
    author = _register(client)
    current = _create(client, author, "Tek")
    _create(client, author, "Taslak", draft=True)

    assert _next(client, current) == NONE


def test_article_is_null_when_only_previous_is_left(client, record_property):
    record_property("wi", "add-next-article#1.3")
    author = _register(client)
    previous = _create(client, author, "Gelinen")
    current = _create(client, author, "Okunan")

    assert _next(client, current, previous=previous) == NONE


def test_article_is_null_when_the_rest_belongs_to_the_reader(client, record_property):
    record_property("wi", "add-next-article#1.3")
    author, reader = _register(client), _register(client, "reader")
    _create(client, reader, "Kendi aynı etiket")
    current = _create(client, author, "Okunan")
    _create(client, reader, "Kendi başka etiket", tags=["z"])
    _create(client, author, "Taslak", draft=True)

    assert _next(client, current, reader) == NONE


# 1.4: sınır durumları


def test_equal_publish_times_are_ordered_by_id(client, session, record_property):
    record_property("wi", "add-next-article#1.4")
    author = _register(client)
    slugs = {title: _create(client, author, title) for title in ("A", "B", "C")}
    for slug in slugs.values():
        _set_values(session, slug, created_at=_year(2001))

    assert _next_title(client, slugs["C"]) == "B"
    assert _next_title(client, slugs["B"]) == "A"
    assert _next_title(client, slugs["A"]) == "C"


def test_due_scheduled_article_can_be_chosen(client, session, record_property):
    record_property("wi", "add-next-article#1.4")
    author = _register(client)
    older = _create(client, author, "Eski")
    due = _create(client, author, "Zamanı gelen", publishAt=FUTURE)
    current = _create(client, author, "Okunan")
    _set_values(session, older, created_at=_year(2001))
    _set_values(session, due, publish_at=_year(2002))
    _set_values(session, current, created_at=_year(2003))

    article = _next(client, current)["article"]

    assert article["title"] == "Zamanı gelen"
    assert article["draft"] is False
    assert datetime.fromisoformat(article["createdAt"]) == _year(2002)


@pytest.mark.parametrize("authorization", ["Token gecersiz", "Bearer x", "Token"])
def test_invalid_token_is_treated_as_anonymous(client, record_property, authorization):
    record_property("wi", "add-next-article#1.4")
    author, reader = _register(client), _register(client, "reader")
    _create(client, author, "Başkasının")
    _create(client, reader, "Okuyucunun")
    current = _create(client, author, "Okunan")

    assert _next_title(client, current, {"Authorization": authorization}) == "Okuyucunun"


def test_previous_given_by_old_slug_is_skipped_among_newest_articles(client, record_property):
    record_property("wi", "add-next-article#1.4")
    author = _register(client)
    _create(client, author, "Öteki", tags=["z"])
    current = _create(client, author, "Okunan")
    old = _create(client, author, "Gelinen", tags=["z"])
    _rename(client, author, old, "Gelinen yeni")

    assert _next_title(client, current, previous=old) == "Öteki"


def test_previous_with_nul_character_is_ignored(client, record_property):
    record_property("wi", "add-next-article#1.4")
    author = _register(client)
    _create(client, author, "A")
    current = _create(client, author, "Okunan")

    assert _next_title(client, current, previous="a\x00b") == "A"
