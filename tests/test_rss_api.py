"""`GET /api/rss/authors/<username>` ve `GET /api/rss/tags/<etiket>`: RSS 2.0 adresleri."""
import html
import re
import secrets
import xml.etree.ElementTree as ET
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from urllib.parse import quote, unquote

import pytest
from sqlalchemy import update

from conduit.models.article import Article

WEB_URL = "https://web.example.test"
DC_CREATOR = "{http://purl.org/dc/elements/1.1/}creator"
RSS_CONTENT_TYPE = "application/rss+xml; charset=utf-8"
PROFILE_NOT_FOUND = {"errors": {"profile": ["not found"]}}
FUTURE = "2099-01-15T12:30:00Z"
# Zamanı gelmiş makalenin yayın zamanı.
DUE = datetime(2002, 1, 1, tzinfo=UTC)
BASE_TIME = datetime(2020, 3, 4, 5, 6, 7, tzinfo=UTC)
RFC_822 = re.compile(
    r"((Mon|Tue|Wed|Thu|Fri|Sat|Sun), )?\d{1,2} (Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec) "
    r"\d{2,4} \d{2}:\d{2}:\d{2} (GMT|UT|Z|[+-]\d{4})"
)


@pytest.fixture(autouse=True)
def _web_url(monkeypatch):
    # Sondaki `/` linklerde `//` üretmemelidir.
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
    return f"/api/rss/authors/{quote(username, safe='')}"


def _tag_path(tag):
    return f"/api/rss/tags/{quote(tag, safe='')}"


def _channel(client, path, headers=None):
    """200 dönen ve ayrıştırılabilen RSS cevabının `channel` öğesi."""
    response = client.get(path, headers=headers)
    assert response.status_code == 200
    root = ET.fromstring(response.content)
    assert root.tag == "rss"
    assert root.get("version") == "2.0"
    channels = root.findall("channel")
    assert len(channels) == 1
    return channels[0]


def _items(client, path, headers=None):
    return _channel(client, path, headers).findall("item")


def _titles(client, path, headers=None):
    return [item.findtext("title") for item in _items(client, path, headers)]


@pytest.mark.parametrize("authorization", [None, "Token bozuk", "Bearer x"], ids=["none", "bad-token", "bad-scheme"])
def test_rss_addresses_do_not_require_or_read_authorization(client, record_property, authorization):
    record_property("wi", "add-rss-feeds#1.1")
    author = _register(client, "yazar")
    _create(client, author, "A", tags=["go"])
    headers = None if authorization is None else {"Authorization": authorization}

    assert _titles(client, _author_path("yazar"), headers) == ["A"]
    assert _titles(client, _tag_path("go"), headers) == ["A"]


@pytest.mark.parametrize("tag", ["a/b", "/", "iki\nsatır", "a/b\nc", "soru?#%&"])
def test_tag_address_accepts_every_character(client, record_property, tag):
    record_property("wi", "add-rss-feeds#1.1")
    author = _register(client, "yazar")
    _create(client, author, "Etiketli", tags=[tag])
    _create(client, author, "Başka", tags=["başka"])

    assert _titles(client, _tag_path(tag)) == ["Etiketli"]


@pytest.mark.parametrize("username", ["ali/veli", "ali\nveli", "ali/veli\ncan", "Işık Ünal?#%"])
def test_author_address_accepts_every_character(client, record_property, username):
    record_property("wi", "add-rss-feeds#1.7")
    author = _register(client, username)
    _create(client, author, "Yazı")

    items = _items(client, _author_path(username))

    assert [item.findtext("title") for item in items] == ["Yazı"]
    assert items[0].findtext(DC_CREATOR) == username


def test_lists_are_newest_published_first_and_pin_is_not_moved_up(client, session, record_property):
    record_property("wi", "add-rss-feeds#1.2")
    author, other = _register(client, "yazar"), _register(client, "baska")
    # Yayın zamanı sırası oluşturma sırasından farklıdır.
    middle = _create(client, author, "Orta", tags=["go"])
    newest = _create(client, author, "Yeni", tags=["go"])
    oldest = _create(client, author, "Eski", tags=["go"])
    foreign = _create(client, other, "Yabancı", tags=["go"])
    for day, slug in enumerate((oldest, middle, foreign, newest)):
        _set(session, slug, created_at=BASE_TIME + timedelta(days=day))
    assert client.post(f"/api/articles/{oldest}/pin", headers=author).status_code == 200

    assert _titles(client, _author_path("yazar")) == ["Yeni", "Orta", "Eski"]
    assert _titles(client, _tag_path("go")) == ["Yeni", "Yabancı", "Orta", "Eski"]


@pytest.mark.parametrize("path", [_author_path("yazar"), _tag_path("go")], ids=["author", "tag"])
def test_list_holds_the_last_twenty_articles(client, session, record_property, path):
    record_property("wi", "add-rss-feeds#1.2")
    author = _register(client, "yazar")
    for number in range(21):
        slug = _create(client, author, f"Yazı {number}", tags=["go"])
        _set(session, slug, created_at=BASE_TIME + timedelta(minutes=number))

    assert _titles(client, path) == [f"Yazı {number}" for number in range(20, 0, -1)]


@pytest.mark.parametrize("username", ["yok", "Yazar", "yaz", "yok/yok", "yok\nyok", "yazar\n", "a\x00b"])
def test_unknown_author_gets_the_profile_not_found_response(client, record_property, username):
    record_property("wi", "add-rss-feeds#1.2")
    _register(client, "yazar")

    response = client.get(_author_path(username))

    assert response.status_code == 404
    assert response.json() == PROFILE_NOT_FOUND


@pytest.mark.parametrize("tag", ["yok", "Go", "g", "golang", "go\n", "a\x00b"])
def test_tag_matches_exactly_and_unused_tag_gives_empty_list(client, record_property, tag):
    record_property("wi", "add-rss-feeds#1.2")
    author = _register(client, "yazar")
    _create(client, author, "A", tags=["go"])

    assert _items(client, _tag_path(tag)) == []


def test_response_is_rss_with_channel_and_item_fields(client, session, record_property):
    record_property("wi", "add-rss-feeds#1.3")
    author = _register(client, "yazar")
    slug = _create(client, author, "Başlık", tags=["go"], description="Açıklama ığüşöç")
    other_slug = _create(client, author, "Öteki", tags=["rust"])
    created = datetime(2021, 11, 5, 23, 59, 58, 987654, tzinfo=UTC)
    _set(session, slug, created_at=created)
    _set(session, other_slug, created_at=BASE_TIME)

    response = client.get(_author_path("yazar"))
    channel = _channel(client, _author_path("yazar"))
    item, other = channel.findall("item")

    assert response.headers["content-type"] == RSS_CONTENT_TYPE
    assert "yazar" in channel.findtext("title")
    assert channel.findtext("description").strip()
    assert item.findtext("title") == "Başlık"
    assert item.findtext("description") == "Açıklama ığüşöç"
    assert item.findtext(DC_CREATOR) == "yazar"
    assert RFC_822.fullmatch(item.findtext("pubDate"))
    assert parsedate_to_datetime(item.findtext("pubDate")) == created.replace(microsecond=0)
    assert item.find("guid").get("isPermaLink") == "false"
    assert item.findtext("guid").strip()
    assert item.findtext("guid") != other.findtext("guid")


def test_tag_response_is_rss_with_channel_fields(client, record_property):
    record_property("wi", "add-rss-feeds#1.3")

    response = client.get(_tag_path("kullanılmayan"))
    channel = _channel(client, _tag_path("kullanılmayan"))

    assert response.headers["content-type"] == RSS_CONTENT_TYPE
    assert "kullanılmayan" in channel.findtext("title")
    assert channel.findtext("description").strip()
    assert channel.findtext("link") == f"{WEB_URL}/tag/{quote('kullanılmayan')}"


def test_guid_stays_the_same_when_the_title_changes(client, record_property):
    record_property("wi", "add-rss-feeds#1.7")
    author = _register(client, "yazar")
    slug = _create(client, author, "Eski başlık")
    [before] = _items(client, _author_path("yazar"))

    updated = client.put(f"/api/articles/{slug}", headers=author, json={"article": {"title": "Yeni başlık"}})
    assert updated.status_code == 200
    new_slug = updated.json()["article"]["slug"]
    [after] = _items(client, _author_path("yazar"))

    assert new_slug != slug
    assert after.findtext("guid") == before.findtext("guid")
    assert after.findtext("link") == f"{WEB_URL}/article/{new_slug}"


def test_links_are_full_web_addresses(client, record_property):
    record_property("wi", "add-rss-feeds#1.4")
    author = _register(client, "yazar")
    slug = _create(client, author, "A", tags=["go"])

    by_author = _channel(client, _author_path("yazar"))
    by_tag = _channel(client, _tag_path("go"))

    assert by_author.findtext("link") == f"{WEB_URL}/profile/yazar"
    assert by_tag.findtext("link") == f"{WEB_URL}/tag/go"
    assert by_author.findtext("item/link") == f"{WEB_URL}/article/{slug}"
    assert by_tag.findtext("item/link") == f"{WEB_URL}/article/{slug}"


@pytest.mark.parametrize("name", ["gezi notları", "a/b", "soru?#%&", "iki\nsatır"])
def test_username_and_tag_are_url_encoded_in_links(client, record_property, name):
    record_property("wi", "add-rss-feeds#1.4")
    author = _register(client, name)
    _create(client, author, "A", tags=[name])

    for path, page in ((_author_path(name), "profile"), (_tag_path(name), "tag")):
        link = _channel(client, path).findtext("link")
        prefix = f"{WEB_URL}/{page}/"

        assert link.startswith(prefix)
        encoded = link.removeprefix(prefix)
        # Ayırıcı, boşluk ve ASCII dışı karakter adreste ham haliyle kalmaz.
        assert re.fullmatch(r"(%[0-9A-Fa-f]{2}|[A-Za-z0-9\-._~!$&'()*+,;=:@])+", encoded)
        assert unquote(encoded) == name


@pytest.mark.parametrize(
    "description",
    ['<img src=x onerror=alert(1)> & "son"', "&lt;b&gt; &amp; 'tek' ]]> <![CDATA[x]]>"],
    ids=["html", "entities-and-cdata"],
)
def test_text_is_plain_xml_text_and_description_is_also_html_escaped(client, record_property, description):
    record_property("wi", "add-rss-feeds#1.5")
    username, tag, title = 'a<b>&"c', "<x>&y", "A & B <c> ]]> &amp;"
    author = _register(client, username)
    _create(client, author, title, tags=[tag], description=description)

    by_author = _channel(client, _author_path(username))
    by_tag = _channel(client, _tag_path(tag))

    assert username in by_author.findtext("title")
    assert tag in by_tag.findtext("title")
    for channel in (by_author, by_tag):
        [item] = channel.findall("item")
        assert item.findtext("title") == title
        assert item.findtext(DC_CREATOR) == username
        assert "<" not in item.findtext("description")
        assert html.unescape(item.findtext("description")) == description


@pytest.mark.parametrize(
    "name",
    ["<img src=x onerror=alert(1)>", "<b>gezi</b> &amp; not", "a > b & c &lt;", "<a href=\"x\">'y'</a>"],
    ids=["html", "html-and-entity", "bare-characters-and-entity", "html-with-quotes"],
)
def test_channel_description_is_html_escaped_and_title_is_not(client, record_property, name):
    record_property("wi", "fix-rss-channel-description#1.1")
    author = _register(client, name)
    _create(client, author, "A", tags=[name])

    for path, expected in (
        (_author_path(name), f"{name} adlı yazarın son yazıları"),
        (_tag_path(name), f"{name} etiketli son yazılar"),
    ):
        channel = _channel(client, path)
        description = channel.findtext("description")

        assert "<" not in description
        assert ">" not in description
        assert html.unescape(description) == expected
        # Tırnak işaretleri escape edilmez.
        assert description.count('"') == expected.count('"')
        assert description.count("'") == expected.count("'")
        assert channel.findtext("title") == f"Conduit: {name}"


def test_channel_description_keeps_quotes_as_written(client, record_property):
    record_property("wi", "fix-rss-channel-description#1.2")
    name = "Ankara'da \"kış\""
    author = _register(client, name)
    _create(client, author, "A", tags=[name])

    by_author = _channel(client, _author_path(name))
    by_tag = _channel(client, _tag_path(name))

    assert by_author.findtext("description") == f"{name} adlı yazarın son yazıları"
    assert by_tag.findtext("description") == f"{name} etiketli son yazılar"
    assert by_author.findtext("title") == f"Conduit: {name}"
    assert by_tag.findtext("title") == f"Conduit: {name}"


def test_channel_description_of_an_unused_tag_is_html_escaped(client, record_property):
    record_property("wi", "fix-rss-channel-description#1.2")
    tag = "<b>x</b>"

    description = _channel(client, _tag_path(tag)).findtext("description")

    assert "<" not in description
    assert html.unescape(description) == f"{tag} etiketli son yazılar"


@pytest.mark.parametrize(
    "forbidden",["\x01", "\x08", "\x0b", "\x0c", "\x1f", "\ufffe", "\uffff"], ids=lambda c: f"U+{ord(c):04X}"
)
def test_characters_forbidden_in_xml_are_removed_from_every_text(client, record_property, forbidden):
    record_property("wi", "add-rss-feeds#1.5")
    username, tag = f"ya{forbidden}zar", f"g{forbidden}o"
    author = _register(client, username)
    _create(client, author, f"Baş{forbidden}lık", tags=[tag], description=f"açık{forbidden}lama")

    by_author = _channel(client, _author_path(username))
    by_tag = _channel(client, _tag_path(tag))

    assert "yazar" in by_author.findtext("title")
    assert "go" in by_tag.findtext("title")
    for channel in (by_author, by_tag):
        [item] = channel.findall("item")
        assert item.findtext("title") == "Başlık"
        assert item.findtext("description") == "açıklama"
        assert item.findtext(DC_CREATOR) == "yazar"


def test_allowed_whitespace_and_non_bmp_characters_are_kept(client, record_property):
    record_property("wi", "add-rss-feeds#1.5")
    author = _register(client, "yazar")
    _create(client, author, "Gezi\t😀\nnotları")

    assert _titles(client, _author_path("yazar")) == ["Gezi\t😀\nnotları"]


@pytest.mark.parametrize("with_token", [False, True], ids=["anonymous", "own-token"])
def test_draft_scheduled_and_deleted_articles_are_left_out(client, record_property, with_token):
    record_property("wi", "add-rss-feeds#1.7")
    author = _register(client, "yazar")
    _create(client, author, "Görünen", tags=["go"])
    _create(client, author, "Taslak", tags=["go"], draft=True)
    _create(client, author, "Zamanlanmış", tags=["go"], publishAt=FUTURE)
    deleted = _create(client, author, "Silinmiş", tags=["go"])
    assert client.delete(f"/api/articles/{deleted}", headers=author).status_code == 204
    headers = author if with_token else None

    assert _titles(client, _author_path("yazar"), headers) == ["Görünen"]
    assert _titles(client, _tag_path("go"), headers) == ["Görünen"]


@pytest.mark.parametrize("path", [_author_path("yazar"), _tag_path("go")], ids=["author", "tag"])
def test_due_article_is_listed_with_its_publish_time(client, session, record_property, path):
    record_property("wi", "add-rss-feeds#1.2")
    author = _register(client, "yazar")
    slug = _create(client, author, "Zamanı gelen", tags=["go"], publishAt=FUTURE)
    _set(session, slug, publish_at=DUE)

    [item] = _items(client, path)

    assert item.findtext("title") == "Zamanı gelen"
    assert parsedate_to_datetime(item.findtext("pubDate")) == DUE
