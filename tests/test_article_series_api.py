"""Yazı serisi: `series` alanı, `GET /api/articles/:slug/series`, `GET /api/user/series` ve dışa aktarma."""
from datetime import UTC, datetime

import pytest
from sqlalchemy import update

from conduit.models.article import Article

INVALID = {"errors": {"series": ["is invalid"]}}
TOO_LONG = {"errors": {"series": ["is too long (maximum is 100 characters)"]}}
NOT_FOUND = {"errors": {"article": ["not found"]}}
NONE = {"series": None}
FUTURE = "2099-01-15T12:30:00Z"


def _register(client, username="jake"):
    user = {"username": username, "email": f"{username}@jake.jake", "password": "jakejake"}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _post(client, headers, title, **fields):
    article = {"title": title, "description": "d", "body": "b", **fields}
    return client.post("/api/articles", headers=headers, json={"article": article})


def _create(client, headers, title, **fields):
    response = _post(client, headers, title, **fields)
    assert response.status_code == 201
    return response.json()["article"]


def _put(client, headers, slug, **article):
    return client.put(f"/api/articles/{slug}", headers=headers, json={"article": article})


def _update(client, headers, slug, **article):
    response = _put(client, headers, slug, **article)
    assert response.status_code == 200
    return response.json()["article"]


def _read(client, slug, headers=None):
    response = client.get(f"/api/articles/{slug}", headers=headers or {})
    assert response.status_code == 200
    return response.json()["article"]


def _series(client, slug, headers=None):
    response = client.get(f"/api/articles/{slug}/series", headers=headers or {})
    assert response.status_code == 200
    return response.json()


def _titles(client, slug):
    return [item["title"] for item in _series(client, slug)["series"]["articles"]]


def _names(client, headers):
    response = client.get("/api/user/series", headers=headers)
    assert response.status_code == 200
    return response.json()


def _delete(client, headers, slug):
    assert client.delete(f"/api/articles/{slug}", headers=headers).status_code == 204


def _restore(client, headers, slug):
    assert client.post(f"/api/user/deleted-articles/{slug}/restore", headers=headers).status_code == 200


def _set_values(session, slug, **values):
    session.execute(update(Article).where(Article.slug == slug).values(**values))
    session.commit()


def _year(year):
    return datetime(year, 1, 1, tzinfo=UTC)


# 1.2: doğrulama


@pytest.mark.parametrize(
    ("sent", "stored"),
    [
        ("  Go   dersleri ", "Go dersleri"),
        ("İleri Go", "İleri Go"),
        ("", None),
        ("   ", None),
        (None, None),
    ],
    ids=["spaces", "case-kept", "empty", "blank", "null"],
)
def test_series_name_is_normalized_on_create_and_update(client, record_property, sent, stored):
    record_property("wi", "add-article-series#1.2")
    headers = _register(client)

    created = _create(client, headers, "yeni", series=sent)
    existing = _create(client, headers, "eski", series="Önceki")
    updated = _update(client, headers, existing["slug"], series=sent)

    assert created["series"] == stored
    assert updated["series"] == stored
    assert _read(client, existing["slug"])["series"] == stored


@pytest.mark.parametrize(
    "name",
    ["a" * 100, "ß" * 100, "  " + "a" * 100 + "  ", "a" * 50 + "     " + "b" * 49],
    ids=["exact", "longer-key", "outer-spaces", "inner-spaces"],
)
def test_length_limit_applies_to_the_normalized_name(client, record_property, name):
    record_property("wi", "add-article-series#1.2")
    headers = _register(client)

    article = _create(client, headers, "uzun", series=name)

    assert article["series"] == " ".join(name.split())


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (5, INVALID),
        (True, INVALID),
        (["Go"], INVALID),
        ({}, INVALID),
        ("a\x00b", INVALID),
        ("a" * 101, TOO_LONG),
        ("a" * 50 + " " + "b" * 50, TOO_LONG),
    ],
    ids=["number", "bool", "list", "object", "nul", "101", "101-with-space"],
)
def test_invalid_series_is_rejected_and_changes_nothing(client, record_property, value, expected):
    record_property("wi", "add-article-series#1.2")
    headers = _register(client)
    before = _create(client, headers, "duran", series="Go dersleri")

    created = _post(client, headers, "reddedilen", series=value)
    updated = _put(client, headers, before["slug"], series=value, body="yeni")

    assert created.status_code == 422
    assert created.json() == expected
    assert updated.status_code == 422
    assert updated.json() == expected
    assert _read(client, before["slug"]) == before
    assert client.get("/api/articles", params={"author": "jake"}).json()["articlesCount"] == 1


# 1.3: karşılaştırma anahtarı


@pytest.mark.parametrize(
    ("name", "key"),
    [
        ("Go Dersleri", "go dersleri"),
        ("İleri Go", "ileri go"),
        ("ILERI GO", "ileri go"),
        ("ılık", "ilik"),
        ("Straße", "strasse"),
        ("ÇĞÖŞÜ", "çğöşü"),
    ],
)
def test_series_key_folds_case_and_turkish_i(record_property, name, key):
    record_property("wi", "add-article-series#1.3")
    from conduit.services.series import series_key

    assert series_key(name) == key


# 1.4: saklama ve Article cevapları


def test_update_keeps_series_when_not_sent_and_removes_it_with_null(client, record_property):
    record_property("wi", "add-article-series#1.4")
    headers = _register(client)
    slug = _create(client, headers, "taslak", series="Go dersleri", draft=True)["slug"]

    assert _update(client, headers, slug, body="yeni")["series"] == "Go dersleri"
    assert _update(client, headers, slug, draft=False)["series"] == "Go dersleri"
    assert _update(client, headers, slug, series="Rust notları")["series"] == "Rust notları"
    assert _read(client, slug)["series"] == "Rust notları"
    assert _update(client, headers, slug, series=None)["series"] is None
    assert _read(client, slug)["series"] is None


@pytest.mark.parametrize("series", ["Go dersleri", None], ids=["in-series", "no-series"])
def test_every_article_response_has_series(client, record_property, series):
    record_property("wi", "add-article-series#1.4")
    author, reader = _register(client), _register(client, "reader")
    assert client.post("/api/profiles/jake/follow", headers=reader).status_code == 200
    fields = {} if series is None else {"series": series}
    _create(client, author, "öteki", tagList=["x"], **fields)
    created = _create(client, author, "okunan", tagList=["x"], **fields)
    draft = _create(client, author, "taslak", draft=True, **fields)
    url = f"/api/articles/{created['slug']}"

    singles = [created, draft, _read(client, created["slug"])]
    for method, path, headers in (
        ("POST", f"{url}/favorite", reader),
        ("DELETE", f"{url}/favorite", reader),
        ("POST", f"{url}/read-later", reader),
        ("POST", f"{url}/comment-lock", author),
        ("DELETE", f"{url}/comment-lock", author),
        ("POST", f"{url}/pin", author),
        ("DELETE", f"{url}/pin", author),
    ):
        response = client.request(method, path, headers=headers)
        assert response.status_code == 200
        singles.append(response.json()["article"])
    listed = []
    for path, headers in (
        ("/api/articles", {}),
        ("/api/articles/feed", reader),
        ("/api/articles/drafts", author),
        ("/api/user/read-later", reader),
    ):
        found = client.get(path, headers=headers).json()["articles"]
        assert found
        listed += [item for item in found if item["author"]["username"] == "jake"]
    listed.append(client.get(f"{url}/next").json()["article"])
    _delete(client, author, created["slug"])
    restored = client.post(f"/api/user/deleted-articles/{created['slug']}/restore", headers=author)
    singles.append(restored.json()["article"])

    assert [article["series"] for article in singles + listed] == [series] * len(singles + listed)


# 1.5: serinin bölümleri


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Token abc.def.ghi"}], ids=["anonymous", "bad-token"])
def test_series_lists_slug_and_title_of_every_part_without_session(client, record_property, headers):
    record_property("wi", "add-article-series#1.5")
    author = _register(client)
    parts = [_create(client, author, title, series="Go dersleri") for title in ("A", "B", "C")]
    _create(client, author, "Başka seri", series="Rust notları")
    _create(client, author, "Serisiz")

    body = _series(client, parts[1]["slug"], headers)

    expected = [{"slug": part["slug"], "title": part["title"]} for part in parts]
    assert body == {"series": {"name": "Go dersleri", "articles": expected}}


def test_series_is_null_for_article_without_series(client, record_property):
    record_property("wi", "add-article-series#1.5")
    author = _register(client)
    _create(client, author, "Öteki serisiz")
    slug = _create(client, author, "Serisiz")["slug"]

    assert _series(client, slug) == NONE


def test_series_is_matched_by_key_and_named_after_the_requested_article(client, record_property):
    record_property("wi", "add-article-series#1.5")
    author, writer = _register(client), _register(client, "writer")
    first = _create(client, author, "A", series="İleri Go")["slug"]
    _create(client, writer, "Başkasının", series="ileri go")
    second = _create(client, author, "B", series="ILERI  go")["slug"]

    for slug, name in ((first, "İleri Go"), (second, "ILERI go")):
        assert _series(client, slug)["series"]["name"] == name
        assert _titles(client, slug) == ["A", "B"]


def test_parts_are_ordered_by_creation_time_then_id(client, session, record_property):
    record_property("wi", "add-article-series#1.5")
    author = _register(client)
    slugs = {title: _create(client, author, title, series="Seri")["slug"] for title in ("A", "B", "C", "D")}
    for title, year in [("A", 2003), ("B", 2001), ("C", 2002), ("D", 2001)]:
        _set_values(session, slugs[title], created_at=_year(year))

    assert _titles(client, slugs["A"]) == ["B", "D", "C", "A"]


def test_series_leaves_out_drafts_scheduled_and_deleted_articles(client, record_property):
    record_property("wi", "add-article-series#1.5")
    author = _register(client)
    shown = _create(client, author, "Yayımlanmış", series="Seri")["slug"]
    _create(client, author, "Taslak", series="Seri", draft=True)
    _create(client, author, "Zamanlanmış", series="Seri", publishAt=FUTURE)
    deleted = _create(client, author, "Silinen", series="Seri")["slug"]
    _delete(client, author, deleted)

    assert _titles(client, shown) == ["Yayımlanmış"]
    _restore(client, author, deleted)
    assert _titles(client, shown) == ["Yayımlanmış", "Silinen"]


def test_due_scheduled_article_is_part_of_the_series(client, session, record_property):
    record_property("wi", "add-article-series#1.5")
    author = _register(client)
    older = _create(client, author, "Eski", series="Seri")["slug"]
    due = _create(client, author, "Zamanı gelen", series="Seri", publishAt=FUTURE)["slug"]
    newer = _create(client, author, "Yeni", series="Seri")["slug"]
    _set_values(session, older, created_at=_year(2001))
    _set_values(session, due, publish_at=_year(2002))
    _set_values(session, newer, created_at=_year(2003))

    assert _titles(client, due) == ["Eski", "Zamanı gelen", "Yeni"]


def test_old_slug_reads_the_series_with_current_slugs(client, record_property):
    record_property("wi", "add-article-series#1.5")
    author = _register(client)
    old = _create(client, author, "Eski başlık", series="Seri")["slug"]
    renamed = _update(client, author, old, title="Yeni başlık")["slug"]
    assert renamed != old

    body = _series(client, old)

    assert body == {"series": {"name": "Seri", "articles": [{"slug": renamed, "title": "Yeni başlık"}]}}


@pytest.mark.parametrize("kind", ["unknown", "draft", "scheduled", "deleted", "nul"])
def test_series_of_missing_or_unpublished_article_is_not_found(client, record_property, kind):
    record_property("wi", "add-article-series#1.5")
    author = _register(client)
    if kind in ("unknown", "nul"):
        slug = {"unknown": "no-such-article", "nul": "a%00b"}[kind]
    else:
        fields = {"draft": {"draft": True}, "scheduled": {"publishAt": FUTURE}, "deleted": {}}[kind]
        slug = _create(client, author, "Gizli", series="Seri", **fields)["slug"]
        if kind == "deleted":
            _delete(client, author, slug)

    for headers in ({}, author):
        response = client.get(f"/api/articles/{slug}/series", headers=headers)

        assert response.status_code == 404
        assert response.json() == NOT_FOUND


# 1.6: yazarın seri adları


def test_own_series_names_include_drafts_once_with_newest_spelling(client, record_property):
    record_property("wi", "add-article-series#1.6")
    author, writer = _register(client), _register(client, "writer")
    _create(client, author, "1", series="İleri Go")
    _create(client, author, "2", series="Rust notları", draft=True)
    _create(client, author, "3", series="ileri  go")
    _create(client, author, "4", series="Zamanlanmış seri", publishAt=FUTURE)
    _create(client, author, "5")
    _create(client, writer, "6", series="Başkasının serisi")

    assert _names(client, author) == {"series": ["Zamanlanmış seri", "ileri go", "Rust notları"]}


def test_series_names_are_ordered_by_newest_creation_time_then_id(client, session, record_property):
    record_property("wi", "add-article-series#1.6")
    author = _register(client)
    for title, name, year in [
        ("1", "Alfa", 2005),
        ("2", "Beta", 2003),
        ("3", "alfa", 2001),
        ("4", "Gama", 2003),
        ("5", "BETA", 2002),
    ]:
        slug = _create(client, author, title, series=name)["slug"]
        _set_values(session, slug, created_at=_year(year))

    assert _names(client, author) == {"series": ["Alfa", "Gama", "Beta"]}


def test_due_scheduled_article_is_ordered_by_its_publish_time(client, session, record_property):
    record_property("wi", "add-article-series#1.6")
    author = _register(client)
    due = _create(client, author, "Zamanı gelen", series="Zamanlanan", publishAt=FUTURE)["slug"]
    other = _create(client, author, "Öteki", series="Öteki")["slug"]
    _set_values(session, due, created_at=_year(2001), publish_at=_year(2003))
    _set_values(session, other, created_at=_year(2002))

    assert _names(client, author) == {"series": ["Zamanlanan", "Öteki"]}


def test_deleted_articles_give_no_series_name(client, record_property):
    record_property("wi", "add-article-series#1.6")
    author = _register(client)
    slug = _create(client, author, "Silinen", series="Go dersleri")["slug"]
    _delete(client, author, slug)

    assert _names(client, author) == {"series": []}
    _restore(client, author, slug)
    assert _names(client, author) == {"series": ["Go dersleri"]}


@pytest.mark.parametrize(
    ("headers", "message"),
    [({}, "is missing"), ({"Authorization": "Token abc.def.ghi"}, "is invalid")],
    ids=["no-header", "bad-token"],
)
def test_series_names_require_valid_token(client, record_property, headers, message):
    record_property("wi", "add-article-series#1.6")

    response = client.get("/api/user/series", headers=headers)

    assert response.status_code == 401
    assert response.json() == {"errors": {"token": [message]}}


# 1.7: dışa aktarma


def test_export_articles_have_series(client, record_property):
    record_property("wi", "add-article-series#1.7")
    author = _register(client)
    _create(client, author, "Serideki", series="Go dersleri")
    _create(client, author, "Serisiz")
    _create(client, author, "Taslak", series="Rust notları", draft=True)

    response = client.get("/api/user/export", headers=author)

    assert response.status_code == 200
    exported = {article["title"]: article["series"] for article in response.json()["articles"]}
    assert exported == {"Serideki": "Go dersleri", "Serisiz": None, "Taslak": "Rust notları"}


# 1.8: sözleşme


def test_openapi_contract_has_the_series_endpoints(client, record_property):
    record_property("wi", "add-article-series#1.8")

    response = client.get("/openapi.json")

    assert response.status_code == 200
    paths = response.json()["paths"]
    assert "get" in paths.get("/api/articles/{slug}/series", {})
    assert "get" in paths.get("/api/user/series", {})
