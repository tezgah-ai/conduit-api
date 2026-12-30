"""İçerik uyarısı (`article.contentWarning`): doğrulama, cevaplar, sürümler, feed'ler, dışa aktarma ve okuma geçmişi."""
import html
import secrets
import xml.etree.ElementTree as ET

import pytest

INVALID = {"errors": {"contentWarning": ["is invalid"]}}
TOO_LONG = {"errors": {"contentWarning": ["is too long (maximum is 200 characters)"]}}
WEB_URL = "https://web.example.test"


@pytest.fixture(autouse=True)
def _web_url(monkeypatch):
    monkeypatch.setenv("WEB_URL", WEB_URL)


def _register(client, username="yazar"):
    """Kullanıcıyı kaydeder ve `Authorization` header'ını döner."""
    user = {"username": username, "email": f"{username}@jake.jake", "password": "jakejake"}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _post(client, headers, **fields):
    article = {"title": f"Uyarılı {secrets.token_hex(4)}", "description": "d", "body": "b", **fields}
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


def _get(client, url, headers=None, **params):
    response = client.get(url, headers=headers or {}, params=params)
    assert response.status_code == 200, response.text
    return response.json()


def _read(client, slug, headers=None):
    return _get(client, f"/api/articles/{slug}", headers)["article"]


# 1.2: doğrulama ve saklama


@pytest.mark.parametrize(
    ("sent", "stored"),
    [
        ("  Kayıp ve   yas ", "Kayıp ve yas"),
        ("Kayıp\nve\r\n\r\nyas\t anlatılıyor\n", "Kayıp ve yas anlatılıyor"),
        ('<b>yas</b> & "veda"', '<b>yas</b> & "veda"'),
        ("", None),
        (" \n\t ", None),
        (None, None),
    ],
    ids=["spaces", "line-breaks", "plain-text", "empty", "blank", "null"],
)
def test_warning_is_normalized_on_create_and_update(client, record_property, sent, stored):
    record_property("wi", "add-content-warnings#1.2")
    headers = _register(client)

    created = _create(client, headers, contentWarning=sent)
    existing = _create(client, headers, contentWarning="Önceki")
    updated = _update(client, headers, existing["slug"], contentWarning=sent)

    assert created["contentWarning"] == stored
    assert _read(client, created["slug"])["contentWarning"] == stored
    assert updated["contentWarning"] == stored
    assert _read(client, existing["slug"])["contentWarning"] == stored


def test_update_without_the_field_keeps_the_warning(client, record_property):
    record_property("wi", "add-content-warnings#1.2")
    headers = _register(client)
    slug = _create(client, headers, contentWarning="Yas")["slug"]

    updated = _update(client, headers, slug, body="yeni")

    assert updated["contentWarning"] == "Yas"
    assert _read(client, slug)["contentWarning"] == "Yas"


@pytest.mark.parametrize(
    "warning",
    ["a" * 200, "ş" * 200, "  " + "a" * 200 + "\n\n", "a" * 100 + "   \r\n  " + "b" * 99],
    ids=["exact", "non-ascii", "outer-spaces", "inner-line-breaks"],
)
def test_length_limit_applies_to_the_normalized_warning(client, record_property, warning):
    record_property("wi", "add-content-warnings#1.7")
    headers = _register(client)
    existing = _create(client, headers)

    created = _create(client, headers, contentWarning=warning)
    updated = _update(client, headers, existing["slug"], contentWarning=warning)

    assert created["contentWarning"] == " ".join(warning.split())
    assert updated["contentWarning"] == " ".join(warning.split())


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (5, INVALID),
        (0, INVALID),
        (False, INVALID),
        (["yas"], INVALID),
        ({}, INVALID),
        ("a\x00b", INVALID),
        ("a" * 201, TOO_LONG),
        ("a" * 100 + "\n" + "b" * 100, TOO_LONG),
    ],
    ids=["number", "zero", "false", "list", "object", "nul", "201", "201-with-line-break"],
)
def test_invalid_warning_is_rejected_and_changes_nothing(client, record_property, value, expected):
    record_property("wi", "add-content-warnings#1.7")
    headers = _register(client)
    before = _create(client, headers, contentWarning="Yas")

    created = _post(client, headers, contentWarning=value)
    updated = _put(client, headers, before["slug"], contentWarning=value, body="yeni")

    assert created.status_code == 422
    assert created.json() == expected
    assert updated.status_code == 422
    assert updated.json() == expected
    assert _read(client, before["slug"]) == before
    assert _get(client, "/api/articles", author="yazar")["articlesCount"] == 1


# 1.2: sürümler


@pytest.mark.parametrize("warning", ["Yeni uyarı", None], ids=["changed", "removed"])
def test_changing_only_the_warning_saves_no_version(client, record_property, warning):
    record_property("wi", "add-content-warnings#1.2")
    headers = _register(client)
    slug = _create(client, headers, contentWarning="Eski uyarı")["slug"]

    updated = _update(client, headers, slug, contentWarning=warning)

    assert updated["contentWarning"] == warning
    assert _get(client, f"/api/articles/{slug}/versions", headers)["versionsCount"] == 0


def test_restoring_a_version_does_not_change_the_warning(client, record_property):
    record_property("wi", "add-content-warnings#1.7")
    headers = _register(client)
    slug = _create(client, headers, body="eski", contentWarning="Eski uyarı")["slug"]
    _update(client, headers, slug, body="yeni", contentWarning="Yeni uyarı")
    [version] = _get(client, f"/api/articles/{slug}/versions", headers)["versions"]

    response = client.post(f"/api/articles/{slug}/versions/{version['id']}/restore", headers=headers)

    assert response.status_code == 200, response.text
    assert response.json()["article"]["body"] == "eski"
    assert response.json()["article"]["contentWarning"] == "Yeni uyarı"
    assert _read(client, slug)["contentWarning"] == "Yeni uyarı"


# 1.3: cevaplar


def test_article_lists_have_the_warning_or_null(client, record_property):
    record_property("wi", "add-content-warnings#1.3")
    writer, reader = _register(client), _register(client, "okur")
    assert client.post("/api/profiles/yazar/follow", headers=reader).status_code == 200
    _create(client, writer, title="Uyarılı", contentWarning="Yas")
    _create(client, writer, title="Uyarısız")
    _create(client, writer, title="Uyarılı taslak", draft=True, contentWarning="Yas")

    listed = _get(client, "/api/articles", author="yazar")["articles"]
    feed = _get(client, "/api/articles/feed", reader)["articles"]
    drafts = _get(client, "/api/articles/drafts", writer)["articles"]

    expected = {"Uyarılı": "Yas", "Uyarısız": None}
    assert {item["title"]: item["contentWarning"] for item in listed} == expected
    assert {item["title"]: item["contentWarning"] for item in feed} == expected
    assert {item["title"]: item["contentWarning"] for item in drafts} == {"Uyarılı taslak": "Yas"}


def test_next_article_has_the_warning(client, record_property):
    record_property("wi", "add-content-warnings#1.3")
    headers = _register(client)
    tag = f"sirada-{secrets.token_hex(4)}"
    older = _create(client, headers, tagList=[tag], contentWarning="Yas")
    newer = _create(client, headers, tagList=[tag])

    found = _get(client, f"/api/articles/{newer['slug']}/next")["article"]

    assert found["slug"] == older["slug"]
    assert found["contentWarning"] == "Yas"


@pytest.mark.parametrize("warning", ["Yas", None], ids=["with-warning", "without-warning"])
def test_shared_draft_has_the_warning_or_null(client, record_property, warning):
    record_property("wi", "add-content-warnings#1.3")
    headers = _register(client)
    slug = _create(client, headers, draft=True, contentWarning=warning)["slug"]
    response = client.post(f"/api/articles/{slug}/share-link", headers=headers)
    assert response.status_code == 200
    token = response.json()["shareLink"]["token"]

    shared = _get(client, f"/api/draft-links/{token}")["article"]

    assert shared["contentWarning"] == warning
    assert shared["body"] == "b"


# 1.4: RSS ve JSON Feed


def _rss_descriptions(client, path):
    response = client.get(path)
    assert response.status_code == 200
    channel = ET.fromstring(response.content).find("channel")
    return {item.findtext("title"): item.findtext("description") for item in channel.findall("item")}


def _json_texts(client, path):
    return {item["title"]: item["content_text"] for item in _get(client, path)["items"]}


@pytest.mark.parametrize("kind", ["authors", "tags"])
def test_feed_descriptions_start_with_the_warning(client, record_property, kind):
    record_property("wi", "add-content-warnings#1.4")
    headers = _register(client)
    tag = f"feed-{secrets.token_hex(4)}"
    description = 'Bir veda <i> & "son"'
    _create(client, headers, title="Uyarılı", description=description, tagList=[tag], contentWarning="<b>yas</b> &")
    _create(client, headers, title="Uyarısız", description=description, tagList=[tag])
    name = "yazar" if kind == "authors" else tag

    rss = _rss_descriptions(client, f"/api/rss/{kind}/{name}")
    texts = _json_texts(client, f"/api/json-feed/{kind}/{name}")

    warned = f"İçerik uyarısı: <b>yas</b> & — {description}"
    assert "<" not in rss["Uyarılı"]
    assert html.unescape(rss["Uyarılı"]) == warned
    assert "<" not in rss["Uyarısız"]
    assert html.unescape(rss["Uyarısız"]) == description
    assert texts == {"Uyarılı": warned, "Uyarısız": description}


def test_characters_forbidden_in_xml_are_removed_from_the_warning_in_rss(client, record_property):
    record_property("wi", "add-content-warnings#1.4")
    headers = _register(client)
    _create(client, headers, title="Denetim", description="Bir veda", contentWarning="y\x01a\ufffes")

    rss = _rss_descriptions(client, "/api/rss/authors/yazar")

    assert html.unescape(rss["Denetim"]) == "İçerik uyarısı: yas — Bir veda"


# 1.5: dışa aktarma


def test_export_articles_have_the_warning_or_null(client, record_property):
    record_property("wi", "add-content-warnings#1.5")
    headers = _register(client)
    _create(client, headers, title="Uyarılı", contentWarning="Yas")
    _create(client, headers, title="Taslak", draft=True, contentWarning="Şiddet")
    _create(client, headers, title="Uyarısız")

    exported = _get(client, "/api/user/export", headers)["articles"]

    assert {item["title"]: item["contentWarning"] for item in exported} == {
        "Uyarılı": "Yas",
        "Taslak": "Şiddet",
        "Uyarısız": None,
    }


# 1.6: okuma geçmişi


def test_reading_history_articles_have_the_warning_or_null(client, record_property):
    record_property("wi", "add-content-warnings#1.6")
    writer, reader = _register(client), _register(client, "okur")
    warned = _create(client, writer, title="Uyarılı", contentWarning="Yas")
    plain = _create(client, writer, title="Uyarısız")
    for article in (warned, plain):
        assert client.post(f"/api/articles/{article['slug']}/reads", headers=reader).status_code == 204

    history = _get(client, "/api/user/history", reader)["history"]

    assert {item["article"]["title"]: item["article"]["contentWarning"] for item in history} == {
        "Uyarılı": "Yas",
        "Uyarısız": None,
    }
