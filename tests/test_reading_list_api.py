"""Okuma listeleri: `/api/user/lists` ve `/api/user/lists/{id}/articles` endpoint'leri.

Sıraya bakan testler gerçekten commit edilen veriyle çalışır: her request kendi transaction'ında olur ve
kayıt zamanları, zaman nasıl üretilirse üretilsin, birbirinden farklıdır.
"""
import secrets

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from conduit.core.database import get_engine
from conduit.main import app

BLANK = "can't be blank"
INVALID = "is invalid"
TAKEN = "has already been taken"
TOO_LONG = "is too long (maximum is 50 characters)"
LIST_NOT_FOUND = {"errors": {"list": ["not found"]}}
ARTICLE_NOT_FOUND = {"errors": {"article": ["not found"]}}
FUTURE = "2099-01-15T12:30:00Z"
# Listeye ait bütün istekler: method, `/api/user/lists/{id}` sonrasındaki yol ve gövde.
LIST_REQUESTS = [
    ("PUT", "", {"list": {"name": "Yeni"}}),
    ("DELETE", "", None),
    ("GET", "/articles", None),
    ("POST", "/articles/{slug}", None),
    ("DELETE", "/articles/{slug}", None),
]
REQUEST_IDS = ["rename", "delete", "articles", "add", "remove"]


def _register(client, username="jake"):
    """Kullanıcıyı kaydeder ve `Authorization` header'ını döner."""
    user = {"username": username, "email": f"{username}@jake.jake", "password": "jakejake"}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _article(client, headers, title="makale", **fields):
    article = {"title": title, "description": "d", "body": "b", **fields}
    response = client.post("/api/articles", headers=headers, json={"article": article})
    assert response.status_code == 201
    return response.json()["article"]["slug"]


def _post_list(client, headers, name):
    return client.post("/api/user/lists", headers=headers, json={"list": {"name": name}})


def _list(client, headers, name="Tatil"):
    response = _post_list(client, headers, name)
    assert response.status_code == 201
    return response.json()["list"]["id"]


def _rename(client, headers, list_id, name):
    return client.put(f"/api/user/lists/{list_id}", headers=headers, json={"list": {"name": name}})


def _lists(client, headers, query=""):
    response = client.get(f"/api/user/lists{query}", headers=headers)
    assert response.status_code == 200
    return response.json()["lists"]


def _names(client, headers):
    return [item["name"] for item in _lists(client, headers)]


def _add(client, headers, list_id, slug):
    return client.post(f"/api/user/lists/{list_id}/articles/{slug}", headers=headers)


def _remove(client, headers, list_id, slug):
    return client.delete(f"/api/user/lists/{list_id}/articles/{slug}", headers=headers)


def _added(client, headers, list_id, slug):
    response = _add(client, headers, list_id, slug)
    assert response.status_code == 200
    return response.json()["list"]


def _articles(client, headers, list_id, query=""):
    response = client.get(f"/api/user/lists/{list_id}/articles{query}", headers=headers)
    assert response.status_code == 200
    return response.json()


def _read(client, headers, slug):
    response = client.get(f"/api/articles/{slug}", headers=headers)
    assert response.status_code == 200
    return response.json()["article"]


@pytest.fixture
def committed():
    """Commit edilen bir okuyucu ve bir yazar; verileri sonda silinir."""
    from conduit.models.article import Article
    from conduit.models.user import User

    suffix = secrets.token_hex(6)
    usernames = (f"list-reader-{suffix}", f"list-writer-{suffix}")
    client = TestClient(app)
    try:
        reader, writer = (_register(client, username) for username in usernames)
        yield {"client": client, "reader": reader, "writer": writer, "suffix": suffix}
    finally:
        with get_engine().begin() as conn:
            ids = list(conn.scalars(select(User.id).where(User.username.in_(usernames))))
            conn.execute(delete(Article).where(Article.author_id.in_(ids)))
            conn.execute(delete(User).where(User.id.in_(ids)))


# 1.1: ad tekilliğinde Türkçe harf eşlemesi


@pytest.mark.parametrize(
    ("first", "second"),
    [("İş", "iş"), ("iş", "İŞ"), ("IŞIK", "ışık"), ("Tatil", "  TATİL ")],
    ids=["dotted", "dotted-upper", "dotless", "spaces"],
)
def test_names_differing_only_in_turkish_case_are_the_same(client, record_property, first, second):
    record_property("wi", "add-reading-lists#1.1")
    headers = _register(client)
    _list(client, headers, first)

    response = _post_list(client, headers, second)

    assert response.status_code == 422
    assert response.json() == {"errors": {"name": [TAKEN]}}
    assert _names(client, headers) == [first]


@pytest.mark.parametrize(("first", "second"), [("IŞIK", "işik"), ("Is", "is")], ids=["upper", "title"])
def test_dotted_and_dotless_i_are_different_letters(client, record_property, first, second):
    record_property("wi", "add-reading-lists#1.1")
    headers = _register(client)
    _list(client, headers, first)

    assert _post_list(client, headers, second).status_code == 201


# 1.2: liste endpoint'leri


def test_create_returns_the_new_list_with_stripped_name(client, record_property):
    record_property("wi", "add-reading-lists#1.2")
    headers = _register(client)

    response = _post_list(client, headers, "  Tatil  ")

    assert response.status_code == 201
    created = response.json()["list"]
    assert created["name"] == "Tatil"
    assert created["articlesCount"] == 0
    assert type(created["id"]) is int
    assert [(item["id"], item["name"], item["articlesCount"]) for item in _lists(client, headers)] == [
        (created["id"], "Tatil", 0)
    ]


def test_lists_are_returned_in_creation_order_and_renaming_keeps_it(committed, record_property):
    record_property("wi", "add-reading-lists#1.2")
    client, headers = committed["client"], committed["reader"]
    ids = [_list(client, headers, name) for name in ("Tatil", "İş", "Ev")]

    assert _rename(client, headers, ids[0], "Yaz").status_code == 200

    assert _names(client, headers) == ["Yaz", "İş", "Ev"]


def test_same_name_is_free_for_another_user(client, record_property):
    record_property("wi", "add-reading-lists#1.2")
    _list(client, _register(client), "İş")
    other = _register(client, "other")

    assert _post_list(client, other, "İş").status_code == 201


@pytest.mark.parametrize("name", ["a" * 50, f"  {'ş' * 50}  "], ids=["plain", "stripped"])
def test_name_of_fifty_characters_is_accepted(client, record_property, name):
    record_property("wi", "add-reading-lists#1.2")
    headers = _register(client)

    response = _post_list(client, headers, name)

    assert response.status_code == 201
    assert response.json()["list"]["name"] == name.strip()


@pytest.mark.parametrize(
    ("body", "message"),
    [
        (None, BLANK),
        ({}, BLANK),
        ({"list": {}}, BLANK),
        ({"list": {"name": None}}, BLANK),
        ({"list": {"name": ""}}, BLANK),
        ({"list": {"name": "   "}}, BLANK),
        ({"list": {"name": "a" * 51}}, TOO_LONG),
        ({"list": {"name": 5}}, INVALID),
        ({"list": {"name": "a\x00b"}}, INVALID),
    ],
    ids=["no-body", "no-list", "no-name", "null", "empty", "spaces", "long", "number", "nul"],
)
@pytest.mark.parametrize("method", ["POST", "PUT"])
def test_invalid_name_is_rejected_and_changes_nothing(client, record_property, method, body, message):
    record_property("wi", "add-reading-lists#1.2")
    headers = _register(client)
    list_id = _list(client, headers)
    path = "/api/user/lists" if method == "POST" else f"/api/user/lists/{list_id}"

    response = client.request(method, path, headers=headers, json=body)

    assert response.status_code == 422
    assert response.json() == {"errors": {"name": [message]}}
    assert _names(client, headers) == ["Tatil"]


def test_rename_changes_name_including_only_its_case(client, record_property):
    record_property("wi", "add-reading-lists#1.2")
    headers = _register(client)
    list_id = _list(client, headers)
    _added(client, headers, list_id, _article(client, headers))

    responses = [_rename(client, headers, list_id, name) for name in ("  Yaz Tatili ", "YAZ TATİLİ")]

    assert [response.status_code for response in responses] == [200, 200]
    assert [response.json()["list"]["name"] for response in responses] == ["Yaz Tatili", "YAZ TATİLİ"]
    assert [response.json()["list"]["articlesCount"] for response in responses] == [1, 1]
    assert _names(client, headers) == ["YAZ TATİLİ"]


def test_rename_to_another_lists_name_is_rejected(client, record_property):
    record_property("wi", "add-reading-lists#1.2")
    headers = _register(client)
    _list(client, headers, "Tatil")
    work = _list(client, headers, "İş")

    response = _rename(client, headers, work, "tatil")

    assert response.status_code == 422
    assert response.json() == {"errors": {"name": [TAKEN]}}
    assert sorted(_names(client, headers)) == sorted(["Tatil", "İş"])


def test_delete_removes_only_that_list(client, record_property):
    record_property("wi", "add-reading-lists#1.2")
    headers = _register(client)
    writer = _register(client, "writer")
    slug = _article(client, writer)
    holiday, work = _list(client, headers, "Tatil"), _list(client, headers, "İş")
    for list_id in (holiday, work):
        _added(client, headers, list_id, slug)
    assert client.post(f"/api/articles/{slug}/read-later", headers=headers).status_code == 200
    assert client.post(f"/api/articles/{slug}/favorite", headers=headers).status_code == 200

    deleted = client.delete(f"/api/user/lists/{holiday}", headers=headers)
    again = client.delete(f"/api/user/lists/{holiday}", headers=headers)

    assert deleted.status_code == 204
    assert again.status_code == 404
    assert again.json() == LIST_NOT_FOUND
    assert [(item["name"], item["articlesCount"]) for item in _lists(client, headers)] == [("İş", 1)]
    article = _read(client, headers, slug)
    assert article["readLater"] is True
    assert article["favorited"] is True


@pytest.mark.parametrize(
    ("headers", "message"),
    [({}, "is missing"), ({"Authorization": "Token abc.def.ghi"}, "is invalid")],
    ids=["no-header", "bad-token"],
)
@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/api/user/lists"),
        ("POST", "/api/user/lists"),
        ("PUT", "/api/user/lists/1"),
        ("DELETE", "/api/user/lists/abc"),
        ("GET", "/api/user/lists/1/articles?limit=abc"),
        ("POST", "/api/user/lists/1/articles/no-such-article"),
        ("DELETE", "/api/user/lists/1/articles/no-such-article"),
    ],
    ids=["lists", "create", "rename", "delete", "articles", "add", "remove"],
)
def test_list_requests_check_identity_first(client, record_property, method, path, headers, message):
    record_property("wi", "add-reading-lists#1.2")

    response = client.request(method, path, headers=headers, json={"list": {"name": 5}})

    assert response.status_code == 401
    assert response.json() == {"errors": {"token": [message]}}


@pytest.mark.parametrize(("method", "suffix", "body"), LIST_REQUESTS, ids=REQUEST_IDS)
def test_another_users_list_is_not_found_and_stays_unchanged(client, record_property, method, suffix, body):
    record_property("wi", "add-reading-lists#1.2")
    owner = _register(client, "owner")
    other = _register(client, "other")
    slug = _article(client, owner)
    list_id = _list(client, owner)
    _added(client, owner, list_id, slug)
    path = f"/api/user/lists/{list_id}{suffix.format(slug=slug)}"

    response = client.request(method, path, headers=other, json=body)

    assert response.status_code == 404
    assert response.json() == LIST_NOT_FOUND
    assert _lists(client, other) == []
    assert [(item["name"], item["articlesCount"]) for item in _lists(client, owner)] == [("Tatil", 1)]


@pytest.mark.parametrize("list_id", ["abc", "-1", "0", "2147483648", "99999999999999999999"])
@pytest.mark.parametrize(("method", "suffix", "body"), LIST_REQUESTS, ids=REQUEST_IDS)
def test_unknown_list_id_is_not_found(client, record_property, method, suffix, body, list_id):
    record_property("wi", "add-reading-lists#1.2")
    headers = _register(client)
    slug = _article(client, headers)
    path = f"/api/user/lists/{list_id}{suffix.format(slug=slug)}"

    response = client.request(method, path, headers=headers, json=body)

    assert response.status_code == 404
    assert response.json() == LIST_NOT_FOUND


@pytest.mark.parametrize(
    ("method", "suffix", "body"),
    [
        ("PUT", "", {"list": {"name": "   "}}),
        ("GET", "/articles?limit=abc", None),
        ("POST", "/articles/no-such-article", None),
        ("DELETE", "/articles/no-such-article", None),
    ],
    ids=["rename", "articles", "add", "remove"],
)
def test_list_ownership_is_checked_before_the_rest(client, record_property, method, suffix, body):
    record_property("wi", "add-reading-lists#1.2")
    list_id = _list(client, _register(client, "owner"))
    other = _register(client, "other")

    response = client.request(method, f"/api/user/lists/{list_id}{suffix}", headers=other, json=body)

    assert response.status_code == 404
    assert response.json() == LIST_NOT_FOUND


# 1.3: listedeki yazılar


def test_article_can_be_in_two_lists_without_changing_it(client, record_property):
    record_property("wi", "add-reading-lists#1.3")
    headers = _register(client)
    slug = _article(client, _register(client, "writer"))
    holiday, work = _list(client, headers, "Tatil"), _list(client, headers, "İş")
    before = _read(client, headers, slug)

    added = [_added(client, headers, list_id, slug) for list_id in (holiday, work)]

    assert [(item["id"], item["name"], item["articlesCount"]) for item in added] == [
        (holiday, "Tatil", 1),
        (work, "İş", 1),
    ]
    assert _read(client, headers, slug) == before


def test_repeated_add_and_remove_give_the_same_result(client, record_property):
    record_property("wi", "add-reading-lists#1.3")
    headers = _register(client)
    slug = _article(client, headers)
    holiday, work = _list(client, headers, "Tatil"), _list(client, headers, "İş")
    _added(client, headers, work, slug)

    added = [_add(client, headers, holiday, slug) for _ in range(2)]
    removed = [_remove(client, headers, holiday, slug) for _ in range(2)]

    assert [response.status_code for response in added + removed] == [200] * 4
    assert [response.json()["list"]["articlesCount"] for response in added + removed] == [1, 1, 0, 0]
    assert [item["articlesCount"] for item in _lists(client, headers)] == [0, 1]


@pytest.mark.parametrize("method", ["POST", "DELETE"])
@pytest.mark.parametrize(
    "changes",
    [None, {"draft": True}, {"publishAt": FUTURE}],
    ids=["missing", "draft", "scheduled"],
)
def test_unpublished_article_is_not_found(client, record_property, method, changes):
    record_property("wi", "add-reading-lists#1.3")
    headers = _register(client)
    list_id = _list(client, headers)
    slug = "no-such-article" if changes is None else _article(client, headers, **changes)

    response = client.request(method, f"/api/user/lists/{list_id}/articles/{slug}", headers=headers)

    assert response.status_code == 404
    assert response.json() == ARTICLE_NOT_FOUND


def test_list_articles_are_newest_added_first_and_paginated(committed, record_property):
    record_property("wi", "add-reading-lists#1.3")
    client, reader, writer = committed["client"], committed["reader"], committed["writer"]
    a, b, c = (_article(client, writer, f"{committed['suffix']} {name}") for name in "ABC")
    list_id = _list(client, reader)
    # Ekleme sırası yayın sırasından farklıdır.
    for slug in (b, a, c):
        _added(client, reader, list_id, slug)

    everything = _articles(client, reader, list_id)
    page = _articles(client, reader, list_id, "?limit=1&offset=1")

    assert [article["slug"] for article in everything["articles"]] == [c, a, b]
    assert [article["slug"] for article in page["articles"]] == [a]
    assert everything["articlesCount"] == page["articlesCount"] == 3
    assert everything["list"]["id"] == list_id
    assert everything["list"]["name"] == "Tatil"
    assert everything["list"]["articlesCount"] == 3


def test_list_articles_look_like_the_article_list_for_the_viewer(client, record_property):
    record_property("wi", "add-reading-lists#1.3")
    headers = _register(client)
    writer = _register(client, "writer")
    slug = _article(client, writer, tagList=["gezi"])
    assert client.post(f"/api/articles/{slug}/favorite", headers=headers).status_code == 200
    assert client.post(f"/api/articles/{slug}/read-later", headers=headers).status_code == 200
    assert client.post("/api/profiles/writer/follow", headers=headers).status_code == 200
    list_id = _list(client, headers)
    _added(client, headers, list_id, slug)
    expected = client.get("/api/articles?author=writer", headers=headers).json()["articles"]

    found = _articles(client, headers, list_id)["articles"]

    assert found == expected
    assert "body" not in found[0]


def test_list_articles_default_page_has_twenty_items(client, record_property):
    record_property("wi", "add-reading-lists#1.3")
    headers = _register(client)
    list_id = _list(client, headers)
    slugs = [_article(client, headers, f"makale {number}") for number in range(21)]
    for slug in slugs:
        _added(client, headers, list_id, slug)

    first = _articles(client, headers, list_id)
    second = _articles(client, headers, list_id, "?offset=20")

    assert len(first["articles"]) == 20
    assert len(second["articles"]) == 1
    assert sorted(article["slug"] for article in first["articles"] + second["articles"]) == sorted(slugs)
    assert first["articlesCount"] == second["articlesCount"] == 21


@pytest.mark.parametrize("field", ["limit", "offset"])
def test_list_articles_reject_invalid_pagination(client, record_property, field):
    record_property("wi", "add-reading-lists#1.3")
    headers = _register(client)
    list_id = _list(client, headers)

    response = client.get(f"/api/user/lists/{list_id}/articles?{field}=abc", headers=headers)

    assert response.status_code == 422
    assert response.json() == {"errors": {field: [INVALID]}}


def test_lists_tell_whether_they_have_the_asked_article(client, record_property):
    record_property("wi", "add-reading-lists#1.3")
    headers = _register(client)
    slug, another = _article(client, headers, "bir"), _article(client, headers, "iki")
    holiday, work = _list(client, headers, "Tatil"), _list(client, headers, "İş")
    _added(client, headers, holiday, slug)
    _added(client, headers, work, another)

    found = _lists(client, headers, f"?article={slug}")

    assert {item["name"]: item["hasArticle"] for item in found} == {"Tatil": True, "İş": False}
    assert {item["name"]: item["articlesCount"] for item in found} == {"Tatil": 1, "İş": 1}


def test_deleted_article_is_hidden_and_not_counted_until_restored(client, record_property):
    record_property("wi", "add-reading-lists#1.3")
    headers = _register(client)
    writer = _register(client, "writer")
    slug, kept = _article(client, writer, "silinecek"), _article(client, writer, "kalan")
    list_id = _list(client, headers)
    _added(client, headers, list_id, slug)

    assert client.delete(f"/api/articles/{slug}", headers=writer).status_code == 204
    hidden = _articles(client, headers, list_id)
    hidden_count = _lists(client, headers)[0]["articlesCount"]
    refused = _add(client, headers, list_id, slug)
    with_kept = _added(client, headers, list_id, kept)
    assert client.post(f"/api/user/deleted-articles/{slug}/restore", headers=writer).status_code == 200
    restored = _articles(client, headers, list_id)

    assert hidden["articles"] == []
    assert hidden["articlesCount"] == 0
    assert hidden["list"]["articlesCount"] == 0
    assert hidden_count == 0
    assert refused.status_code == 404
    assert refused.json() == ARTICLE_NOT_FOUND
    assert with_kept["articlesCount"] == 1
    assert sorted(article["slug"] for article in restored["articles"]) == sorted([slug, kept])
    assert restored["articlesCount"] == 2
