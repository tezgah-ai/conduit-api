"""Makale kaynakları (`article.sources`): doğrulama, sıra, cevaplar ve sürümler."""
import json

import pytest

BLANK = ["can't be blank"]
INVALID = ["is invalid"]
TOO_MANY = ["can't have more than 10 items"]
A = {"name": "A", "url": "https://example.com/a"}
B = {"name": "B", "url": "http://example.org/b?q=1#bolum"}
C = {"name": "C", "url": "https://tr.wikipedia.org/wiki/C"}
URL_PREFIX = "https://example.com/"


def _register(client, username="yazar"):
    """Kullanıcıyı kaydeder ve `Authorization` header'ını döner."""
    user = {"username": username, "email": f"{username}@jake.jake", "password": "jakejake"}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _post(client, headers, **fields):
    article = {"title": "Kaynaklı", "description": "d", "body": "b", **fields}
    return client.post("/api/articles", headers=headers, json={"article": article})


def _create(client, headers, **fields):
    response = _post(client, headers, **fields)
    assert response.status_code == 201, response.text
    return response.json()["article"]


def _put(client, headers, slug, **fields):
    return client.put(f"/api/articles/{slug}", headers=headers, json={"article": fields})


def _update(client, headers, slug, **fields):
    response = _put(client, headers, slug, **fields)
    assert response.status_code == 200, response.text
    return response.json()["article"]


def _read(client, slug, headers=None):
    response = client.get(f"/api/articles/{slug}", headers=headers or {})
    assert response.status_code == 200
    return response.json()["article"]


def _count(client):
    return client.get("/api/articles", params={"author": "yazar"}).json()["articlesCount"]


# 1.3: yazma ve okuma


def test_sources_are_stored_and_returned_in_sent_order(client, record_property):
    record_property("wi", "add-article-sources#1.3")
    headers = _register(client)

    created = _create(client, headers, sources=[C, A, B])

    assert created["sources"] == [C, A, B]
    assert _read(client, created["slug"])["sources"] == [C, A, B]


@pytest.mark.parametrize("fields", [{}, {"sources": []}], ids=["not-sent", "empty"])
def test_article_without_sources_has_empty_list(client, record_property, fields):
    record_property("wi", "add-article-sources#1.3")
    headers = _register(client)

    created = _create(client, headers, **fields)

    assert created["sources"] == []
    assert _read(client, created["slug"])["sources"] == []


def test_update_reorders_and_replaces_sources(client, record_property):
    record_property("wi", "add-article-sources#1.5")
    headers = _register(client)
    slug = _create(client, headers, sources=[A, B, C])["slug"]

    assert _update(client, headers, slug, sources=[C, A, B])["sources"] == [C, A, B]
    assert _read(client, slug)["sources"] == [C, A, B]
    assert _update(client, headers, slug, sources=[B])["sources"] == [B]
    assert _read(client, slug)["sources"] == [B]


def test_update_without_sources_keeps_them_and_empty_list_removes_them(client, record_property):
    record_property("wi", "add-article-sources#1.3")
    headers = _register(client)
    slug = _create(client, headers, sources=[B, A])["slug"]

    assert _update(client, headers, slug, description="yeni")["sources"] == [B, A]
    assert _read(client, slug)["sources"] == [B, A]
    assert _update(client, headers, slug, sources=[])["sources"] == []
    assert _read(client, slug)["sources"] == []


def test_other_single_article_responses_have_sources(client, record_property):
    record_property("wi", "add-article-sources#1.3")
    headers = _register(client)
    slug = _create(client, headers, sources=[A, B])["slug"]

    response = client.post(f"/api/articles/{slug}/favorite", headers=headers)

    assert response.status_code == 200
    assert response.json()["article"]["sources"] == [A, B]


def test_article_lists_do_not_have_sources(client, record_property):
    record_property("wi", "add-article-sources#1.3")
    writer, reader = _register(client), _register(client, "okur")
    assert client.post("/api/profiles/yazar/follow", headers=reader).status_code == 200
    _create(client, writer, sources=[A])
    _create(client, writer, title="Taslak", draft=True, sources=[B])

    responses = [
        client.get("/api/articles"),
        client.get("/api/articles/feed", headers=reader),
        client.get("/api/articles/drafts", headers=writer),
    ]

    for response in responses:
        assert response.status_code == 200
        (item,) = response.json()["articles"]
        assert "sources" not in item


def test_shared_draft_has_sources_in_order(client, record_property):
    record_property("wi", "add-article-sources#1.3")
    headers = _register(client)
    slug = _create(client, headers, draft=True, sources=[B, A])["slug"]
    response = client.post(f"/api/articles/{slug}/share-link", headers=headers)
    assert response.status_code == 200
    token = response.json()["shareLink"]["token"]

    shared = client.get(f"/api/draft-links/{token}")

    assert shared.status_code == 200
    assert shared.json()["article"]["sources"] == [B, A]


# 1.3: kaynaklar sürümlenen alan değildir


def test_changing_only_sources_saves_no_version(client, record_property):
    record_property("wi", "add-article-sources#1.5")
    headers = _register(client)
    slug = _create(client, headers, sources=[A])["slug"]

    assert _update(client, headers, slug, sources=[B, C])["sources"] == [B, C]

    response = client.get(f"/api/articles/{slug}/versions", headers=headers)
    assert response.status_code == 200
    assert response.json()["versionsCount"] == 0


def test_restoring_a_version_keeps_current_sources(client, record_property):
    record_property("wi", "add-article-sources#1.5")
    headers = _register(client)
    slug = _create(client, headers, sources=[A])["slug"]
    _update(client, headers, slug, body="ikinci", sources=[B])
    _update(client, headers, slug, sources=[C, B])
    versions = client.get(f"/api/articles/{slug}/versions", headers=headers).json()["versions"]
    assert len(versions) == 1

    response = client.post(f"/api/articles/{slug}/versions/{versions[0]['id']}/restore", headers=headers)

    assert response.status_code == 200
    assert response.json()["article"]["body"] == "b"
    assert response.json()["article"]["sources"] == [C, B]
    assert _read(client, slug)["sources"] == [C, B]


# 1.2: doğrulama


def _assert_rejected(client, sources, errors):
    """`sources` hem oluşturmada hem güncellemede 422 alır; hiçbir şey kaydedilmez ve değişmez."""
    headers = _register(client)
    before = _create(client, headers, sources=[A])

    created = _post(client, headers, sources=sources)
    updated = _put(client, headers, before["slug"], title="Değişmesin", sources=sources)

    for response in (created, updated):
        assert response.status_code == 422, response.text
        assert response.json() == {"errors": errors}
    assert _count(client) == 1
    assert _read(client, before["slug"], headers) == before


@pytest.mark.parametrize(
    "sources",
    ["x", None, 1, True, A, [1], ["x"], [None], [[]], [A, 1]],
    ids=["string", "null", "number", "bool", "object", "int-item", "str-item", "null-item", "list-item", "mixed"],
)
def test_wrong_type_of_list_or_item_is_invalid(client, record_property, sources):
    record_property("wi", "add-article-sources#1.2")

    _assert_rejected(client, sources, {"sources": INVALID})


def test_more_than_ten_sources_are_rejected(client, record_property):
    record_property("wi", "add-article-sources#1.2")

    _assert_rejected(client, [A] * 11, {"sources": TOO_MANY})


def test_ten_sources_are_accepted(client, record_property):
    record_property("wi", "add-article-sources#1.2")
    headers = _register(client)
    sources = [{"name": f"K{n}", "url": f"{URL_PREFIX}{n}"} for n in range(10)]

    assert _create(client, headers, sources=sources)["sources"] == sources


@pytest.mark.parametrize(("field", "key"), [("name", "sourceName"), ("url", "sourceUrl")])
@pytest.mark.parametrize("value", ["missing", None, "", " \t\n "], ids=["missing", "null", "empty", "spaces"])
def test_missing_or_blank_name_and_url_are_rejected(client, record_property, field, key, value):
    record_property("wi", "add-article-sources#1.2")
    source = {**A, field: value}
    if value == "missing":
        del source[field]

    _assert_rejected(client, [B, source], {key: BLANK})


@pytest.mark.parametrize(("field", "key"), [("name", "sourceName"), ("url", "sourceUrl")])
@pytest.mark.parametrize("value", [1, True, ["x"], {"a": "b"}], ids=["number", "bool", "list", "object"])
def test_name_and_url_must_be_strings(client, record_property, field, key, value):
    record_property("wi", "add-article-sources#1.2")

    _assert_rejected(client, [{**A, field: value}], {key: INVALID})


@pytest.mark.parametrize(
    "url",
    [
        "javascript:alert(1)",
        "data:text/html,x",
        "ftp://example.com/dosya",
        "mailto:a@example.com",
        "example.com",
        "//example.com",
        "http:example.com",
        "https://",
        "https:///yol",
        "https://?q=1",
        "https://:80",
        "https://[",
        "https://example.com/a b",
        "https://exa mple.com",
        "https://example.com/a\tb",
        "https://example.com/a\nb",
        "https://example.com/a\u00a0b",
        "https://example.com/a\x01b",
        "https://example.com/a\x7fb",
    ],
)
def test_url_that_is_not_a_web_address_is_invalid(client, record_property, url):
    record_property("wi", "add-article-sources#1.2")

    _assert_rejected(client, [{"name": "A", "url": url}], {"sourceUrl": INVALID})


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost:8000/yol",
        "https://127.0.0.1",
        "https://tr.wikipedia.org/wiki/İstanbul",
        "https://example.com/a%20b?x=1&y=2#z",
    ],
)
def test_web_addresses_are_accepted_as_sent(client, record_property, url):
    record_property("wi", "add-article-sources#1.2")
    headers = _register(client)

    assert _create(client, headers, sources=[{"name": "A", "url": url}])["sources"] == [{"name": "A", "url": url}]


@pytest.mark.parametrize(
    ("source", "errors"),
    [
        ({**A, "name": "ş" * 201}, {"sourceName": ["is too long (maximum is 200 characters)"]}),
        (
            {**A, "url": URL_PREFIX + "a" * (2001 - len(URL_PREFIX))},
            {"sourceUrl": ["is too long (maximum is 2000 characters)"]},
        ),
    ],
    ids=["name", "url"],
)
def test_too_long_name_and_url_are_rejected(client, record_property, source, errors):
    record_property("wi", "add-article-sources#1.2")

    _assert_rejected(client, [source], errors)


def test_edge_spaces_are_stripped_before_length_is_checked(client, record_property):
    record_property("wi", "add-article-sources#1.2")
    headers = _register(client)
    name = "ş" * 200
    url = URL_PREFIX + "a" * (2000 - len(URL_PREFIX))

    created = _create(client, headers, sources=[{"name": f"  {name}\n", "url": f"\t{url}  "}])

    assert created["sources"] == [{"name": name, "url": url}]
    assert _read(client, created["slug"])["sources"] == [{"name": name, "url": url}]


def test_unknown_keys_of_a_source_are_ignored(client, record_property):
    record_property("wi", "add-article-sources#1.2")
    headers = _register(client)

    created = _create(client, headers, sources=[{**A, "id": 7, "note": "x"}])

    assert created["sources"] == [A]
    assert _read(client, created["slug"])["sources"] == [A]


@pytest.mark.parametrize("character", ["\x00", "\ud800"], ids=["nul", "surrogate"])
@pytest.mark.parametrize(("field", "key"), [("name", "sourceName"), ("url", "sourceUrl")])
def test_text_that_cannot_be_stored_is_invalid(client, record_property, field, key, character):
    record_property("wi", "add-article-sources#1.2")
    headers = _register(client)
    source = {**A, field: A[field] + character + "x"}
    article = {"title": "t", "description": "d", "body": "b", "sources": [source]}

    # `json.dumps` karakteri `\uXXXX` olarak yazar; istemci surrogate'i doğrudan kodlayamaz.
    response = client.post(
        "/api/articles",
        headers={**headers, "Content-Type": "application/json"},
        content=json.dumps({"article": article}).encode(),
    )

    assert response.status_code == 422
    assert response.json() == {"errors": {key: INVALID}}
    assert _count(client) == 0


def test_source_errors_are_reported_with_other_field_errors(client, record_property):
    record_property("wi", "add-article-sources#1.2")
    headers = _register(client)

    response = _post(client, headers, title="", sources="x")

    assert response.status_code == 422
    assert response.json() == {"errors": {"title": BLANK, "sources": INVALID}}
