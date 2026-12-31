"""`GET /api/user/following/opml`: takip edilen yazarların OPML 2.0 çıktısı."""
import secrets
import xml.etree.ElementTree as ET
from urllib.parse import quote

import pytest

WEB_URL = "https://web.example.test"
PATH = "/api/user/following/opml"
OPML_CONTENT_TYPE = "text/x-opml; charset=utf-8"
PASSWORD = "jakejake"


@pytest.fixture(autouse=True)
def _web_url(monkeypatch):
    # Sondaki `/` adreslerde `//` üretmemelidir.
    monkeypatch.setenv("WEB_URL", f"{WEB_URL}/")


def _register(client, username):
    user = {"username": username, "email": f"u{secrets.token_hex(8)}@jake.jake", "password": PASSWORD}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _profile_path(username, action):
    return f"/api/profiles/{quote(username, safe='')}/{action}"


def _follow(client, headers, username):
    assert client.post(_profile_path(username, "follow"), headers=headers).status_code == 200


def _opml(client, headers):
    """200 dönen ve ayrıştırılabilen OPML cevabının kök öğesi."""
    response = client.get(PATH, headers=headers)
    assert response.status_code == 200
    assert response.headers["content-type"] == OPML_CONTENT_TYPE
    root = ET.fromstring(response.content)
    assert root.tag == "opml"
    assert root.get("version") == "2.0"
    assert len(root.findall("body")) == 1
    return root


def _outlines(client, headers):
    return _opml(client, headers).findall("body/outline")


def _names(client, headers):
    return [outline.get("text") for outline in _outlines(client, headers)]


def test_followed_authors_are_listed_in_username_order(client, record_property):
    record_property("wi", "add-following-opml-export#1.1")
    reader = _register(client, "okur")
    other = _register(client, "baska")
    for name in ("zeynep", "ayse", "mehmet", "yabanci", "takipsiz"):
        _register(client, name)
    for name in ("zeynep", "ayse", "mehmet"):
        _follow(client, reader, name)
    _follow(client, other, "yabanci")

    assert _names(client, reader) == ["ayse", "mehmet", "zeynep"]


def test_unfollowed_author_is_left_out(client, record_property):
    record_property("wi", "add-following-opml-export#1.1")
    reader = _register(client, "okur")
    for name in ("kalan", "birakilan"):
        _register(client, name)
        _follow(client, reader, name)
    assert client.delete(_profile_path("birakilan", "follow"), headers=reader).status_code == 200

    assert _names(client, reader) == ["kalan"]


def test_document_has_the_title_and_rss_outlines(client, record_property):
    record_property("wi", "add-following-opml-export#1.2")
    reader = _register(client, "okur")
    author = _register(client, "yazili")
    _register(client, "yazisiz")
    article = {"title": "A", "description": "d", "body": "b", "tagList": []}
    assert client.post("/api/articles", headers=author, json={"article": article}).status_code == 201
    _follow(client, reader, "yazili")
    _follow(client, reader, "yazisiz")

    root = _opml(client, reader)

    assert root.findtext("head/title") == "Conduit: takip ettiklerim"
    outlines = root.findall("body/outline")
    assert [(o.get("type"), o.get("text")) for o in outlines] == [("rss", "yazili"), ("rss", "yazisiz")]


def test_addresses_are_full_web_addresses(client, record_property):
    record_property("wi", "add-following-opml-export#1.3")
    reader = _register(client, "okur")
    _register(client, "yazar")
    _follow(client, reader, "yazar")

    [outline] = _outlines(client, reader)

    assert outline.get("xmlUrl") == f"{WEB_URL}/api/rss/authors/yazar"
    assert outline.get("htmlUrl") == f"{WEB_URL}/profile/yazar"


@pytest.mark.parametrize(
    "username",
    ['Ali ş/veli & "can" <x>', "soru?#%&", "iki\nsatır\tve\rdönüş"],
    ids=["markup", "url-reserved", "whitespace"],
)
def test_special_username_is_kept_and_url_encoded(client, record_property, username):
    record_property("wi", "add-following-opml-export#1.3")
    reader = _register(client, "okur")
    author = _register(client, "yazar")
    _follow(client, reader, "yazar")
    # Takip adresi satır sonlu username'i eşleştirmez; yazar takipten sonra adını değiştirir.
    renamed = client.put("/api/user", headers=author, json={"user": {"username": username}})
    assert renamed.status_code == 200

    [outline] = _outlines(client, reader)

    encoded = quote(username, safe="")
    assert outline.get("text") == username
    assert outline.get("xmlUrl") == f"{WEB_URL}/api/rss/authors/{encoded}"
    assert outline.get("htmlUrl") == f"{WEB_URL}/profile/{encoded}"
    feed = client.get(outline.get("xmlUrl").removeprefix(WEB_URL))
    assert feed.status_code == 200


@pytest.mark.parametrize("forbidden", ["\x01", "\x0b", "\x1f", "\ufffe"], ids=lambda c: f"U+{ord(c):04X}")
def test_characters_forbidden_in_xml_are_removed_from_the_text(client, record_property, forbidden):
    record_property("wi", "add-following-opml-export#1.3")
    username = f"ya{forbidden}zar"
    reader = _register(client, "okur")
    _register(client, username)
    _follow(client, reader, username)

    [outline] = _outlines(client, reader)

    assert outline.get("text") == "yazar"
    # Adres temizlenmiş adı değil, gerçek username'i taşır; yoksa RSS bulunamaz.
    assert outline.get("xmlUrl") == f"{WEB_URL}/api/rss/authors/{quote(username, safe='')}"


def test_following_nobody_gives_a_valid_empty_document(client, record_property):
    record_property("wi", "add-following-opml-export#1.4")
    reader = _register(client, "okur")
    follower = _register(client, "takipci")
    # Kullanıcıyı takip eden biri, kullanıcının takip listesine girmez.
    _follow(client, follower, "okur")

    assert _outlines(client, reader) == []


@pytest.mark.parametrize(
    ("headers", "expected"),
    [
        (None, {"errors": {"token": ["is missing"]}}),
        ({"Authorization": "Token abc.def.ghi"}, {"errors": {"token": ["is invalid"]}}),
    ],
    ids=["missing", "invalid"],
)
def test_opml_requires_a_valid_token(client, record_property, headers, expected):
    record_property("wi", "add-following-opml-export#1.4")

    response = client.get(PATH, headers=headers)

    assert response.status_code == 401
    assert response.json() == expected


def test_author_who_deleted_the_account_is_left_out(client, record_property):
    record_property("wi", "add-following-opml-export#1.4")
    reader = _register(client, "okur")
    _register(client, "kalan")
    leaving = _register(client, "giden")
    _follow(client, reader, "kalan")
    _follow(client, reader, "giden")
    deleted = client.request("DELETE", "/api/user", headers=leaving, json={"user": {"password": PASSWORD}})
    assert deleted.status_code == 204

    assert _names(client, reader) == ["kalan"]


def test_muted_but_followed_author_is_still_listed(client, record_property):
    record_property("wi", "add-following-opml-export#1.5")
    reader = _register(client, "okur")
    for name in ("acik", "susturulan"):
        _register(client, name)
        _follow(client, reader, name)
    assert client.post(_profile_path("susturulan", "mute"), headers=reader).status_code == 200

    outlines = _outlines(client, reader)

    assert [(o.get("text"), o.get("xmlUrl")) for o in outlines] == [
        ("acik", f"{WEB_URL}/api/rss/authors/acik"),
        ("susturulan", f"{WEB_URL}/api/rss/authors/susturulan"),
    ]


@pytest.mark.parametrize("blocker", ["okur", "engelli"], ids=["reader-blocks", "author-blocks"])
def test_blocked_author_is_left_out(client, record_property, blocker):
    record_property("wi", "add-following-opml-export#1.4")
    users = {name: _register(client, name) for name in ("okur", "kalan", "engelli")}
    _follow(client, users["okur"], "kalan")
    _follow(client, users["okur"], "engelli")
    blocked = "engelli" if blocker == "okur" else "okur"
    assert client.post(_profile_path(blocked, "block"), headers=users[blocker]).status_code == 200

    assert _names(client, users["okur"]) == ["kalan"]
