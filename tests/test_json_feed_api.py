"""`GET /api/json-feed/authors/<username>` ve `GET /api/json-feed/tags/<etiket>`: JSON Feed 1.1 adresleri."""
import html
import re
import secrets
import xml.etree.ElementTree as ET
from datetime import UTC, datetime, timedelta
from urllib.parse import quote, unquote

import pytest
from sqlalchemy import update

from conduit.models.article import Article

WEB_URL = "https://web.example.test"
JSON_FEED_CONTENT_TYPE = "application/feed+json; charset=utf-8"
JSON_FEED_VERSION = "https://jsonfeed.org/version/1.1"
PROFILE_NOT_FOUND = {"errors": {"profile": ["not found"]}}
FUTURE = "2099-01-15T12:30:00Z"
# Zamanı gelmiş makalenin yayın zamanı.
DUE = datetime(2002, 1, 1, tzinfo=UTC)
BASE_TIME = datetime(2020, 3, 4, 5, 6, 7, tzinfo=UTC)


@pytest.fixture(autouse=True)
def _web_url(monkeypatch):
    # Sondaki `/` adreslerde `//` üretmemelidir.
    monkeypatch.setenv("WEB_URL", f"{WEB_URL}/")


def _register(client, username):
    user = {"username": username, "email": f"u{secrets.token_hex(8)}@jake.jake", "password": "jakejake"}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _create(client, headers, title, tags=(), description="d", **fields):
    article = {"title": title, "description": description, "body": "b", "tagList": list(tags), **fields}
    response = client.post("/api/articles", headers=headers, json={"article": article})
    assert response.status_code == 201
    return response.json()["article"]["slug"]


def _set(session, slug, **values):
    session.execute(update(Article).where(Article.slug == slug).values(**values))
    session.commit()


def _author_path(username):
    return f"/api/json-feed/authors/{quote(username, safe='')}"


def _tag_path(tag):
    return f"/api/json-feed/tags/{quote(tag, safe='')}"


def _feed(client, path, headers=None):
    """200 dönen JSON Feed cevabının gövdesi."""
    response = client.get(path, headers=headers)
    assert response.status_code == 200
    assert response.headers["content-type"] == JSON_FEED_CONTENT_TYPE
    feed = response.json()
    assert feed["version"] == JSON_FEED_VERSION
    return feed


def _items(client, path, headers=None):
    return _feed(client, path, headers)["items"]


def _titles(client, path, headers=None):
    return [item["title"] for item in _items(client, path, headers)]


def _channel(client, path):
    """Aynı yazarın ya da etiketin RSS `channel` öğesi."""
    response = client.get(path.replace("/api/json-feed/", "/api/rss/"))
    assert response.status_code == 200
    return ET.fromstring(response.content).find("channel")


@pytest.mark.parametrize("authorization", [None, "Token bozuk", "Bearer x"], ids=["none", "bad-token", "bad-scheme"])
def test_json_feed_addresses_do_not_require_or_read_authorization(client, record_property, authorization):
    record_property("wi", "add-json-feed#1.1")
    author = _register(client, "yazar")
    _create(client, author, "A", tags=["go"])
    headers = None if authorization is None else {"Authorization": authorization}

    assert _titles(client, _author_path("yazar"), headers) == ["A"]
    assert _titles(client, _tag_path("go"), headers) == ["A"]


@pytest.mark.parametrize("tag", ["a/b", "/", "iki\nsatır", "a/b\nc", "soru?#%&", "gezi notları"])
def test_tag_address_accepts_every_character(client, record_property, tag):
    record_property("wi", "add-json-feed#1.1")
    author = _register(client, "yazar")
    _create(client, author, "Etiketli", tags=[tag])
    _create(client, author, "Başka", tags=["başka"])

    assert _titles(client, _tag_path(tag)) == ["Etiketli"]


@pytest.mark.parametrize("username", ["ali/veli", "ali\nveli", "ali/veli\ncan", "Işık Ünal?#%"])
def test_author_address_accepts_every_character(client, record_property, username):
    record_property("wi", "add-json-feed#1.1")
    author = _register(client, username)
    _create(client, author, "Yazı")

    [item] = _items(client, _author_path(username))

    assert item["title"] == "Yazı"
    assert item["authors"] == [{"name": username}]


@pytest.mark.parametrize("username", ["yok", "Yazar", "yaz", "yok/yok", "yok\nyok", "yazar\n", "a\x00b"])
def test_unknown_author_gets_the_profile_not_found_response(client, record_property, username):
    record_property("wi", "add-json-feed#1.1")
    _register(client, "yazar")

    response = client.get(_author_path(username))

    assert response.status_code == 404
    assert response.json() == PROFILE_NOT_FOUND


@pytest.mark.parametrize("tag", ["yok", "Go", "g", "golang", "go\n", "a\x00b"])
def test_tag_matches_exactly_and_unused_tag_gives_empty_list(client, record_property, tag):
    record_property("wi", "add-json-feed#1.1")
    author = _register(client, "yazar")
    _create(client, author, "A", tags=["go"])

    assert _items(client, _tag_path(tag)) == []


@pytest.mark.parametrize("path", [_author_path("yazar"), _tag_path("go")], ids=["author", "tag"])
def test_list_holds_the_last_twenty_articles(client, session, record_property, path):
    record_property("wi", "add-json-feed#1.1")
    author = _register(client, "yazar")
    for number in range(21):
        slug = _create(client, author, f"Yazı {number}", tags=["go"])
        _set(session, slug, created_at=BASE_TIME + timedelta(minutes=number))

    assert _titles(client, path) == [f"Yazı {number}" for number in range(20, 0, -1)]


@pytest.mark.parametrize(
    ("path", "page", "name"),
    [(_author_path("yazar"), "profile", "yazar"), (_tag_path("go"), "tag", "go")],
    ids=["author", "tag"],
)
def test_feed_fields_match_the_rss_channel(client, record_property, path, page, name):
    record_property("wi", "add-json-feed#1.2")
    author = _register(client, "yazar")
    _create(client, author, "A", tags=["go"])

    feed = _feed(client, path)
    channel = _channel(client, path)

    assert feed["title"] == channel.findtext("title")
    # RSS `description` HTML sayılır; JSON Feed aynı metni düz metin verir.
    assert feed["description"] == html.unescape(channel.findtext("description"))
    assert feed["home_page_url"] == f"{WEB_URL}/{page}/{name}"
    assert feed["feed_url"] == f"{WEB_URL}{path}"


@pytest.mark.parametrize("name", ["gezi notları", "a/b", "soru?#%&", "iki\nsatır"])
def test_username_and_tag_are_url_encoded_in_addresses(client, record_property, name):
    record_property("wi", "add-json-feed#1.2")
    author = _register(client, name)
    _create(client, author, "A", tags=[name])

    for path, page, kind in ((_author_path(name), "profile", "authors"), (_tag_path(name), "tag", "tags")):
        feed = _feed(client, path)

        for url, prefix in (
            (feed["home_page_url"], f"{WEB_URL}/{page}/"),
            (feed["feed_url"], f"{WEB_URL}/api/json-feed/{kind}/"),
        ):
            assert url.startswith(prefix)
            encoded = url.removeprefix(prefix)
            # Ayırıcı, boşluk ve ASCII dışı karakter adreste ham haliyle kalmaz.
            assert re.fullmatch(r"(%[0-9A-Fa-f]{2}|[A-Za-z0-9\-._~!$&'()*+,;=:@])+", encoded)
            assert unquote(encoded) == name
        assert _titles(client, feed["feed_url"].removeprefix(WEB_URL)) == ["A"]


def test_author_with_only_a_draft_gets_an_empty_list(client, record_property):
    record_property("wi", "add-json-feed#1.2")
    author = _register(client, "yazar")
    _create(client, author, "Taslak", draft=True)

    assert _items(client, _author_path("yazar")) == []


def test_item_fields(client, session, record_property):
    record_property("wi", "add-json-feed#1.3")
    author = _register(client, "yazar")
    slug = _create(client, author, "Başlık", tags=["go"], description="Açıklama ığüşöç")
    other_slug = _create(client, author, "Öteki")
    _set(session, slug, created_at=datetime(2021, 11, 5, 23, 59, 58, 987654, tzinfo=UTC))
    _set(session, other_slug, created_at=BASE_TIME)

    item, other = _items(client, _author_path("yazar"))
    rss_item = _channel(client, _author_path("yazar")).find("item")

    assert item["id"] == rss_item.findtext("guid")
    assert item["id"] != other["id"]
    assert item["url"] == f"{WEB_URL}/article/{slug}"
    assert item["title"] == "Başlık"
    assert item["content_text"] == "Açıklama ığüşöç"
    assert item["date_published"] == "2021-11-05T23:59:58Z"
    assert item["authors"] == [{"name": "yazar"}]


@pytest.mark.parametrize(
    "description",
    ['<img src=x onerror=alert(1)> & "son"', "&lt;b&gt; &amp; 'tek' ]]> <![CDATA[x]]>"],
    ids=["html", "entities-and-cdata"],
)
def test_text_is_given_as_written_without_html(client, record_property, description):
    record_property("wi", "add-json-feed#1.3")
    username, tag, title = 'a<b>&"c', "<x>&y", "A & B <c>\t😀\n&amp;"
    author = _register(client, username)
    _create(client, author, title, tags=[tag], description=description)

    for path in (_author_path(username), _tag_path(tag)):
        [item] = _items(client, path)

        assert item["title"] == title
        assert item["content_text"] == description
        assert item["authors"] == [{"name": username}]
        assert "content_html" not in item


@pytest.mark.parametrize(
    "name",
    ["<img src=x onerror=alert(1)>", "<b>gezi</b> &amp; not", "Ankara'da \"kış\"", "a > b & c"],
    ids=["html", "html-and-entity", "quotes", "bare-characters"],
)
def test_feed_description_and_title_stay_plain_text(client, record_property, name):
    record_property("wi", "fix-rss-channel-description#1.2")
    author = _register(client, name)
    _create(client, author, "A", tags=[name])

    by_author = _feed(client, _author_path(name))
    by_tag = _feed(client, _tag_path(name))

    assert by_author["description"] == f"{name} adlı yazarın son yazıları"
    assert by_tag["description"] == f"{name} etiketli son yazılar"
    assert by_author["title"] == f"Conduit: {name}"
    assert by_tag["title"] == f"Conduit: {name}"


@pytest.mark.parametrize("path", [_author_path("yazar"), _tag_path("go")], ids=["author", "tag"])
def test_due_article_is_listed_with_its_publish_time(client, session, record_property, path):
    record_property("wi", "add-json-feed#1.3")
    author = _register(client, "yazar")
    slug = _create(client, author, "Zamanı gelen", tags=["go"], publishAt=FUTURE)
    _set(session, slug, publish_at=DUE)

    [item] = _items(client, path)

    assert item["title"] == "Zamanı gelen"
    assert item["date_published"] == "2002-01-01T00:00:00Z"


@pytest.mark.parametrize("with_token", [False, True], ids=["anonymous", "own-token"])
def test_lists_the_same_articles_in_the_same_order_as_rss(client, session, record_property, with_token):
    record_property("wi", "add-json-feed#1.4")
    author, other = _register(client, "yazar"), _register(client, "baska")
    # Yayın zamanı sırası oluşturma sırasından farklıdır.
    middle = _create(client, author, "Orta", tags=["go"])
    newest = _create(client, author, "Yeni", tags=["go"])
    oldest = _create(client, author, "Eski", tags=["go"])
    foreign = _create(client, other, "Yabancı", tags=["go"])
    for day, slug in enumerate((oldest, middle, foreign, newest)):
        _set(session, slug, created_at=BASE_TIME + timedelta(days=day))
    assert client.post(f"/api/articles/{oldest}/pin", headers=author).status_code == 200
    _create(client, author, "Taslak", tags=["go"], draft=True)
    _create(client, author, "Zamanlanmış", tags=["go"], publishAt=FUTURE)
    deleted = _create(client, author, "Silinmiş", tags=["go"])
    assert client.delete(f"/api/articles/{deleted}", headers=author).status_code == 204
    headers = author if with_token else None

    for path, titles in (
        (_author_path("yazar"), ["Yeni", "Orta", "Eski"]),
        (_tag_path("go"), ["Yeni", "Yabancı", "Orta", "Eski"]),
    ):
        items = _items(client, path, headers)
        guids = [item.findtext("guid") for item in _channel(client, path).findall("item")]

        assert [item["title"] for item in items] == titles
        assert [item["id"] for item in items] == guids
