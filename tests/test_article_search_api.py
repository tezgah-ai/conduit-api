"""`GET /api/articles` endpoint'inin `q` parametresiyle metin araması."""
from datetime import datetime, timezone

import pytest
from sqlalchemy import delete, update

from conduit.models.article import Article

TOO_LONG = {"errors": {"q": ["is too long (maximum is 100 characters)"]}}
EMPTY = {"articles": [], "articlesCount": 0}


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


def _create(client, headers, title="Başlık", description="Açıklama", body="Gövde", tags=(), draft=False):
    article = {"title": title, "description": description, "body": body, "tagList": list(tags), "draft": draft}
    response = client.post("/api/articles", headers=headers, json={"article": article})
    assert response.status_code == 201
    return response.json()["article"]


def _list(client, headers=None, **params):
    response = client.get("/api/articles", params=params, headers=headers)
    assert response.status_code == 200
    return response.json()


def _titles(body):
    return [article["title"] for article in body["articles"]]


def _set_created_at(session, slug, year):
    created_at = datetime(year, 1, 1, tzinfo=timezone.utc)
    session.execute(update(Article).where(Article.slug == slug).values(created_at=created_at))
    session.commit()


# 1.1: `q` parametresinin işlenmesi


@pytest.mark.parametrize("q", ["   zebra   ", "\t zebra \n"], ids=["spaces", "tab-and-newline"])
def test_search_ignores_surrounding_whitespace(client, record_property, q):
    record_property("wi", "add-article-search#1.1")
    headers = _register(client)
    _create(client, headers, "zebra")
    _create(client, headers, "Other")

    body = _list(client, q=q)

    assert _titles(body) == ["zebra"]
    assert body["articlesCount"] == 1


@pytest.mark.parametrize("blank", ["", "   "], ids=["empty", "spaces"])
def test_blank_search_does_not_filter_unlike_unmatched_word(client, record_property, blank):
    record_property("wi", "add-article-search#1.1")
    headers = _register(client)
    _create(client, headers, "A")
    _create(client, headers, "B")

    assert _list(client, q="nomatch") == EMPTY
    body = _list(client, q=blank)
    assert _titles(body) == ["B", "A"]
    assert body["articlesCount"] == 2


@pytest.mark.parametrize(
    "q",
    ["a" * 101, "ç" * 101, "a" * 50 + " " + "b" * 50],
    ids=["ascii", "non-ascii", "inner-space-counts"],
)
def test_search_rejects_text_longer_than_100_characters(client, record_property, q):
    record_property("wi", "add-article-search#1.1")

    response = client.get("/api/articles", params={"q": q})

    assert response.status_code == 422
    assert response.json() == TOO_LONG


@pytest.mark.parametrize(
    "q",
    ["a" * 100, "ç" * 100, "   " + "a" * 100 + "   "],
    ids=["ascii", "non-ascii", "surrounding-space-not-counted"],
)
def test_search_accepts_text_of_100_characters(client, record_property, q):
    record_property("wi", "add-article-search#1.1")
    headers = _register(client)
    _create(client, headers, "Other")
    _create(client, headers, q.strip())

    body = _list(client, q=q)

    assert _titles(body) == [q.strip()]
    assert body["articlesCount"] == 1


@pytest.mark.parametrize("q", ["\x00", "zebra\x00", "zebra \x00"], ids=["only", "suffix", "separate-word"])
def test_search_with_nul_character_matches_nothing(client, record_property, q):
    record_property("wi", "add-article-search#1.1")
    _create(client, _register(client), "zebra")

    assert _list(client, q=q) == EMPTY


# 1.2: arama koşulu


@pytest.mark.parametrize("field", ["title", "description", "body"])
def test_search_matches_part_of_text_field_ignoring_case(client, record_property, field):
    record_property("wi", "add-article-search#1.2")
    headers = _register(client)
    found = _create(client, headers, **{"title": "Found", field: "preZeBrApost"})
    _create(client, headers, "Other")

    body = _list(client, q="zEbRa")

    assert [article["slug"] for article in body["articles"]] == [found["slug"]]
    assert body["articlesCount"] == 1


def test_search_matches_part_of_a_tag_ignoring_case(client, record_property):
    record_property("wi", "add-article-search#1.2")
    headers = _register(client)
    _create(client, headers, "Tagged", tags=["first", "preZeBrApost"])
    _create(client, headers, "Other", tags=["first"])

    body = _list(client, q="zEbRa")

    assert _titles(body) == ["Tagged"]
    assert body["articlesCount"] == 1


@pytest.mark.parametrize("q", ["abcd", "ab,cd", "{ab"], ids=["joined", "comma-joined", "array-syntax"])
def test_search_matches_within_a_single_tag_only(client, record_property, q):
    record_property("wi", "add-article-search#1.2")
    headers = _register(client)
    _create(client, headers, "Split", tags=["ab", "cd"])
    _create(client, headers, "Literal", tags=[f"x{q}y"])

    body = _list(client, q=q)

    assert _titles(body) == ["Literal"]
    assert body["articlesCount"] == 1


def test_search_requires_every_word_in_any_field(client, record_property):
    record_property("wi", "add-article-search#1.2")
    headers = _register(client)
    _create(client, headers, "alpha all", description="bravo", body="charlie", tags=["delta"])
    _create(client, headers, "alpha partial", description="bravo", body="charlie")

    body = _list(client, q="delta   charlie bravo alpha")

    assert _titles(body) == ["alpha all"]
    assert body["articlesCount"] == 1


@pytest.mark.parametrize(
    ("q", "title"),
    [("%", "100% sure"), ("_", "snake_case"), ("\\", "back\\slash"), ("50%_", "at 50%_ now"), ("a\\b", "a\\b")],
    ids=["percent", "underscore", "backslash", "combined", "backslash-between-letters"],
)
def test_search_treats_special_characters_literally(client, record_property, q, title):
    record_property("wi", "add-article-search#1.2")
    headers = _register(client)
    _create(client, headers, title)
    _create(client, headers, "50ab ab")

    body = _list(client, q=q)

    assert _titles(body) == [title]
    assert body["articlesCount"] == 1


def test_search_excludes_drafts_even_for_their_author(client, record_property):
    record_property("wi", "add-article-search#1.2")
    headers = _register(client)
    _create(client, headers, "zebra published")
    _create(client, headers, "zebra draft", draft=True)
    _create(client, headers, "Other")

    body = _list(client, headers=headers, q="zebra")

    assert _titles(body) == ["zebra published"]
    assert body["articlesCount"] == 1


def test_search_orders_by_created_at_newest_first(client, session, record_property):
    record_property("wi", "add-article-search#1.2")
    headers = _register(client)
    for title, year in [("zebra A", 2003), ("zebra B", 2001), ("zebra C", 2002), ("Other", 2004)]:
        _set_created_at(session, _create(client, headers, title)["slug"], year)

    assert _titles(_list(client, q="zebra")) == ["zebra A", "zebra C", "zebra B"]


@pytest.mark.parametrize(
    ("params", "titles", "count"),
    [
        ({"tag": "dragons"}, ["zebra C", "zebra A"], 2),
        ({"author": "jake"}, ["zebra B", "zebra A"], 2),
        ({"favorited": "fan"}, ["zebra C", "zebra B"], 2),
        ({"tag": "dragons", "author": "other", "favorited": "fan"}, ["zebra C"], 1),
        ({"limit": 1}, ["zebra C"], 3),
        ({"limit": 1, "offset": 1}, ["zebra B"], 3),
        ({"offset": 3}, [], 3),
    ],
    ids=["tag", "author", "favorited", "all-filters", "limit", "limit-and-offset", "offset-past-end"],
)
def test_search_combines_with_filters_and_pagination(client, record_property, params, titles, count):
    record_property("wi", "add-article-search#1.2")
    jake = _register(client)
    other = _register(client, "other")
    fan = _register(client, "fan")
    _create(client, jake, "zebra A", tags=["dragons"])
    second = _create(client, jake, "zebra B")
    third = _create(client, other, "zebra C", tags=["dragons"])
    unmatched = _create(client, other, "Other", tags=["dragons"])
    _create(client, jake, "Other by jake")
    for article in (second, third, unmatched):
        assert client.post(f"/api/articles/{article['slug']}/favorite", headers=fan).status_code == 200
    # `Other` aramaya uymaz ama `tag`, `author=other` ve `favorited` süzgeçlerine uyar.
    assert client.post(f"/api/articles/{unmatched['slug']}/favorite", headers=jake).status_code == 200

    body = _list(client, q="zebra", **params)

    assert _titles(body) == titles
    assert body["articlesCount"] == count


# 1.3: arama cevabı


def test_search_results_keep_the_list_format(client, record_property):
    record_property("wi", "add-article-search#1.3")
    headers = _register(client)
    created = _create(client, headers, "zebra", tags=["training", "dragons"])
    _create(client, headers, "Other")

    body = _list(client, q="zebra")

    expected = {key: value for key, value in created.items() if key not in ("body", "sources", "id")}
    assert body == {"articles": [expected], "articlesCount": 1}
