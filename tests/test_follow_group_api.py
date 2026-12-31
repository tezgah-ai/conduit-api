"""Takip edilen yazar grupları: `/api/user/groups` endpoint'leri.

Sıraya bakan testler gerçekten commit edilen veriyle çalışır: her request kendi transaction'ında olur ve
kayıt zamanları, zaman nasıl üretilirse üretilsin, birbirinden farklıdır.
"""
import secrets

import pytest
from fastapi.testclient import TestClient

from conduit.main import app

PASSWORD = "jakejake"
BLANK = "can't be blank"
INVALID = "is invalid"
TAKEN = "has already been taken"
TOO_LONG = "is too long (maximum is 50 characters)"
LIMIT_REACHED = {"errors": {"groups": ["limit reached (maximum is 10)"]}}
GROUP_NOT_FOUND = {"errors": {"group": ["not found"]}}
PROFILE_NOT_FOUND = {"errors": {"profile": ["not found"]}}
NOT_FOLLOWED = {"errors": {"author": ["is not followed"]}}
FUTURE = "2099-01-15T12:30:00Z"
# Gruba ait bütün istekler: method, `/api/user/groups/{id}` sonrasındaki yol ve gövde.
GROUP_REQUESTS = [
    ("PUT", "", {"group": {"name": "Yeni"}}),
    ("DELETE", "", None),
    ("GET", "/articles", None),
    ("POST", "/authors/{author}", None),
    ("DELETE", "/authors/{author}", None),
]
REQUEST_IDS = ["rename", "delete", "articles", "add", "remove"]


def _register(client, username="jake"):
    """Kullanıcıyı kaydeder ve `Authorization` header'ını döner."""
    user = {"username": username, "email": f"{username}@jake.jake", "password": PASSWORD}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _article(client, headers, title="makale", **fields):
    article = {"title": title, "description": "d", "body": "b", **fields}
    response = client.post("/api/articles", headers=headers, json={"article": article})
    assert response.status_code == 201
    return response.json()["article"]["slug"]


def _follow(client, headers, username):
    assert client.post(f"/api/profiles/{username}/follow", headers=headers).status_code == 200


def _followed_author(client, reader, username):
    """`username` yazarını kaydeder ve `reader`a takip ettirir; yazarın header'ını döner."""
    headers = _register(client, username)
    _follow(client, reader, username)
    return headers


def _post_group(client, headers, name):
    return client.post("/api/user/groups", headers=headers, json={"group": {"name": name}})


def _group(client, headers, name="Yemek"):
    response = _post_group(client, headers, name)
    assert response.status_code == 201
    return response.json()["group"]["id"]


def _rename(client, headers, group_id, name):
    return client.put(f"/api/user/groups/{group_id}", headers=headers, json={"group": {"name": name}})


def _groups(client, headers):
    response = client.get("/api/user/groups", headers=headers)
    assert response.status_code == 200
    return response.json()["groups"]


def _names(client, headers):
    return [group["name"] for group in _groups(client, headers)]


def _members(client, headers):
    return {group["name"]: group["authors"] for group in _groups(client, headers)}


def _add(client, headers, group_id, username):
    return client.post(f"/api/user/groups/{group_id}/authors/{username}", headers=headers)


def _added(client, headers, group_id, username):
    response = _add(client, headers, group_id, username)
    assert response.status_code == 200
    return response.json()["group"]


def _remove(client, headers, group_id, username):
    return client.delete(f"/api/user/groups/{group_id}/authors/{username}", headers=headers)


def _articles(client, headers, group_id, query=""):
    response = client.get(f"/api/user/groups/{group_id}/articles{query}", headers=headers)
    assert response.status_code == 200
    return response.json()


def _titles(found):
    return [article["title"] for article in found["articles"]]


@pytest.fixture
def committed():
    """Commit edilen bir okuyucu ve `x`, `y` yazarları; hesaplar sonda silinir."""
    suffix = secrets.token_hex(6)
    client = TestClient(app)
    names = {role: f"group-{role}-{suffix}" for role in ("reader", "x", "y")}
    headers = {}
    try:
        for role, username in names.items():
            headers[role] = _register(client, username)
        yield {"client": client, "names": names, "suffix": suffix, **headers}
    finally:
        for own in headers.values():
            client.request("DELETE", "/api/user", headers=own, json={"user": {"password": PASSWORD}})


# 1.2: grup endpoint'leri


def test_create_returns_the_new_empty_group_with_stripped_name(client, record_property):
    record_property("wi", "add-follow-groups#1.2")
    headers = _register(client)

    response = _post_group(client, headers, "  Yemek  ")

    assert response.status_code == 201
    created = response.json()["group"]
    assert type(created["id"]) is int
    assert created == {"id": created["id"], "name": "Yemek", "authors": []}
    assert _groups(client, headers) == [created]


def test_groups_are_returned_in_creation_order_and_renaming_keeps_it(committed, record_property):
    record_property("wi", "add-follow-groups#1.2")
    client, headers = committed["client"], committed["reader"]
    ids = [_group(client, headers, name) for name in ("Yemek", "İş", "Ev")]

    assert _rename(client, headers, ids[0], "Mutfak").status_code == 200

    assert _names(client, headers) == ["Mutfak", "İş", "Ev"]


@pytest.mark.parametrize(
    ("first", "second"),
    [("İş", "iş"), ("iş", "İŞ"), ("IŞIK", "ışık"), ("Yemek", "  YEMEK ")],
    ids=["dotted", "dotted-upper", "dotless", "spaces"],
)
def test_names_differing_only_in_turkish_case_are_the_same(client, record_property, first, second):
    record_property("wi", "add-follow-groups#1.1")
    headers = _register(client)
    _group(client, headers, first)

    response = _post_group(client, headers, second)

    assert response.status_code == 422
    assert response.json() == {"errors": {"name": [TAKEN]}}
    assert _names(client, headers) == [first]


def test_dotted_and_dotless_i_are_different_letters(client, record_property):
    record_property("wi", "add-follow-groups#1.1")
    headers = _register(client)
    _group(client, headers, "IŞIK")

    assert _post_group(client, headers, "işik").status_code == 201


def test_same_name_is_free_for_another_user(client, record_property):
    record_property("wi", "add-follow-groups#1.1")
    _group(client, _register(client), "İş")

    assert _post_group(client, _register(client, "other"), "İş").status_code == 201


@pytest.mark.parametrize("name", ["a" * 50, f"  {'ş' * 50}  "], ids=["plain", "stripped"])
def test_name_of_fifty_characters_is_accepted(client, record_property, name):
    record_property("wi", "add-follow-groups#1.2")
    headers = _register(client)

    response = _post_group(client, headers, name)

    assert response.status_code == 201
    assert response.json()["group"]["name"] == name.strip()


@pytest.mark.parametrize(
    ("body", "message"),
    [
        (None, BLANK),
        ({}, BLANK),
        ({"group": {}}, BLANK),
        ({"group": {"name": None}}, BLANK),
        ({"group": {"name": ""}}, BLANK),
        ({"group": {"name": "   "}}, BLANK),
        ({"group": {"name": "a" * 51}}, TOO_LONG),
        ({"group": {"name": 5}}, INVALID),
        ({"group": {"name": "a\x00b"}}, INVALID),
    ],
    ids=["no-body", "no-group", "no-name", "null", "empty", "spaces", "long", "number", "nul"],
)
@pytest.mark.parametrize("method", ["POST", "PUT"])
def test_invalid_name_is_rejected_and_changes_nothing(client, record_property, method, body, message):
    record_property("wi", "add-follow-groups#1.2")
    headers = _register(client)
    group_id = _group(client, headers)
    path = "/api/user/groups" if method == "POST" else f"/api/user/groups/{group_id}"

    response = client.request(method, path, headers=headers, json=body)

    assert response.status_code == 422
    assert response.json() == {"errors": {"name": [message]}}
    assert _names(client, headers) == ["Yemek"]


def test_rename_keeps_authors_and_allows_changing_only_the_case(client, record_property):
    record_property("wi", "add-follow-groups#1.2")
    headers = _register(client)
    _followed_author(client, headers, "veli")
    group_id = _group(client, headers)
    _added(client, headers, group_id, "veli")

    responses = [_rename(client, headers, group_id, name) for name in ("  Ev İşi ", "EV İŞİ")]

    assert [response.status_code for response in responses] == [200, 200]
    assert [response.json()["group"] for response in responses] == [
        {"id": group_id, "name": "Ev İşi", "authors": ["veli"]},
        {"id": group_id, "name": "EV İŞİ", "authors": ["veli"]},
    ]
    assert _members(client, headers) == {"EV İŞİ": ["veli"]}


def test_rename_to_another_groups_name_is_rejected(client, record_property):
    record_property("wi", "add-follow-groups#1.2")
    headers = _register(client)
    _group(client, headers, "Yemek")
    work = _group(client, headers, "İş")

    response = _rename(client, headers, work, "yemek")

    assert response.status_code == 422
    assert response.json() == {"errors": {"name": [TAKEN]}}
    assert sorted(_names(client, headers)) == sorted(["Yemek", "İş"])


def test_eleventh_group_is_refused_until_one_is_deleted(client, record_property):
    record_property("wi", "add-follow-groups#1.2")
    headers = _register(client)
    ids = [_group(client, headers, f"grup {number}") for number in range(10)]

    refused = _post_group(client, headers, "yeni")
    renamed = _rename(client, headers, ids[0], "başka ad")
    other = _post_group(client, _register(client, "other"), "yeni")
    assert client.delete(f"/api/user/groups/{ids[1]}", headers=headers).status_code == 204
    accepted = _post_group(client, headers, "yeni")

    assert refused.status_code == 422
    assert refused.json() == LIMIT_REACHED
    assert renamed.status_code == 200
    assert other.status_code == 201
    assert accepted.status_code == 201
    assert len(_groups(client, headers)) == 10


def test_delete_removes_only_that_group_and_keeps_the_follow(client, record_property):
    record_property("wi", "add-follow-groups#1.2")
    headers = _register(client)
    _followed_author(client, headers, "veli")
    food, work = _group(client, headers, "Yemek"), _group(client, headers, "İş")
    for group_id in (food, work):
        _added(client, headers, group_id, "veli")

    deleted = client.delete(f"/api/user/groups/{food}", headers=headers)
    again = client.delete(f"/api/user/groups/{food}", headers=headers)

    assert deleted.status_code == 204
    assert again.status_code == 404
    assert again.json() == GROUP_NOT_FOUND
    assert _members(client, headers) == {"İş": ["veli"]}
    assert client.get("/api/profiles/veli", headers=headers).json()["profile"]["following"] is True


@pytest.mark.parametrize(
    ("headers", "message"),
    [({}, "is missing"), ({"Authorization": "Token abc.def.ghi"}, "is invalid")],
    ids=["no-header", "bad-token"],
)
@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/api/user/groups"),
        ("POST", "/api/user/groups"),
        ("PUT", "/api/user/groups/1"),
        ("DELETE", "/api/user/groups/abc"),
        ("GET", "/api/user/groups/1/articles?limit=abc"),
        ("POST", "/api/user/groups/1/authors/nobody"),
        ("DELETE", "/api/user/groups/1/authors/nobody"),
    ],
    ids=["groups", "create", "rename", "delete", "articles", "add", "remove"],
)
def test_group_requests_check_identity_first(client, record_property, method, path, headers, message):
    record_property("wi", "add-follow-groups#1.2")

    response = client.request(method, path, headers=headers, json={"group": {"name": 5}})

    assert response.status_code == 401
    assert response.json() == {"errors": {"token": [message]}}


@pytest.mark.parametrize(("method", "suffix", "body"), GROUP_REQUESTS, ids=REQUEST_IDS)
def test_another_users_group_is_not_found_and_stays_unchanged(client, record_property, method, suffix, body):
    record_property("wi", "add-follow-groups#1.2")
    owner = _register(client, "owner")
    other = _register(client, "other")
    _followed_author(client, owner, "veli")
    _follow(client, other, "veli")
    group_id = _group(client, owner)
    _added(client, owner, group_id, "veli")
    path = f"/api/user/groups/{group_id}{suffix.format(author='veli')}"

    response = client.request(method, path, headers=other, json=body)

    assert response.status_code == 404
    assert response.json() == GROUP_NOT_FOUND
    assert _groups(client, other) == []
    assert _groups(client, owner) == [{"id": group_id, "name": "Yemek", "authors": ["veli"]}]


@pytest.mark.parametrize("group_id", ["abc", "-1", "0", "2147483648", "99999999999999999999"])
@pytest.mark.parametrize(("method", "suffix", "body"), GROUP_REQUESTS, ids=REQUEST_IDS)
def test_unknown_group_id_is_not_found(client, record_property, method, suffix, body, group_id):
    record_property("wi", "add-follow-groups#1.2")
    headers = _register(client)
    _followed_author(client, headers, "veli")
    path = f"/api/user/groups/{group_id}{suffix.format(author='veli')}"

    response = client.request(method, path, headers=headers, json=body)

    assert response.status_code == 404
    assert response.json() == GROUP_NOT_FOUND


@pytest.mark.parametrize(
    ("method", "suffix", "body"),
    [
        ("PUT", "", {"group": {"name": "   "}}),
        ("GET", "/articles?limit=abc", None),
        ("POST", "/authors/nobody", None),
        ("DELETE", "/authors/nobody", None),
    ],
    ids=["rename", "articles", "add", "remove"],
)
def test_group_ownership_is_checked_before_the_rest(client, record_property, method, suffix, body):
    record_property("wi", "add-follow-groups#1.2")
    group_id = _group(client, _register(client, "owner"))
    other = _register(client, "other")

    response = client.request(method, f"/api/user/groups/{group_id}{suffix}", headers=other, json=body)

    assert response.status_code == 404
    assert response.json() == GROUP_NOT_FOUND


# 1.3: gruptaki yazarlar


def test_author_can_be_in_two_groups_and_authors_are_alphabetical(client, record_property):
    record_property("wi", "add-follow-groups#1.3")
    headers = _register(client)
    for username in ("zeynep", "ayse", "mehmet"):
        _followed_author(client, headers, username)
    food, work = _group(client, headers, "Yemek"), _group(client, headers, "İş")

    for username in ("zeynep", "ayse", "mehmet"):
        last = _added(client, headers, food, username)
    _added(client, headers, work, "ayse")

    assert last == {"id": food, "name": "Yemek", "authors": ["ayse", "mehmet", "zeynep"]}
    assert _members(client, headers) == {"Yemek": ["ayse", "mehmet", "zeynep"], "İş": ["ayse"]}


def test_repeated_add_and_remove_give_the_same_result(client, record_property):
    record_property("wi", "add-follow-groups#1.3")
    headers = _register(client)
    _followed_author(client, headers, "veli")
    food, work = _group(client, headers, "Yemek"), _group(client, headers, "İş")
    _added(client, headers, work, "veli")

    added = [_add(client, headers, food, "veli") for _ in range(2)]
    removed = [_remove(client, headers, food, "veli") for _ in range(2)]

    assert [response.status_code for response in added + removed] == [200] * 4
    assert [response.json()["group"]["authors"] for response in added + removed] == [["veli"], ["veli"], [], []]
    assert _members(client, headers) == {"Yemek": [], "İş": ["veli"]}
    assert client.get("/api/profiles/veli", headers=headers).json()["profile"]["following"] is True


def test_username_with_slash_can_be_added_and_removed(client, record_property):
    record_property("wi", "add-follow-groups#1.3")
    headers = _register(client)
    _followed_author(client, headers, "ali/veli")
    group_id = _group(client, headers)

    added = _added(client, headers, group_id, "ali/veli")
    removed = _remove(client, headers, group_id, "ali/veli")

    assert added["authors"] == ["ali/veli"]
    assert removed.status_code == 200
    assert removed.json()["group"]["authors"] == []


@pytest.mark.parametrize("username", ["stranger", "jake"], ids=["not-followed", "self"])
def test_author_who_is_not_followed_cannot_be_added(client, record_property, username):
    record_property("wi", "add-follow-groups#1.3")
    headers = _register(client)
    _register(client, "stranger")
    group_id = _group(client, headers)

    response = _add(client, headers, group_id, username)

    assert response.status_code == 422
    assert response.json() == NOT_FOLLOWED
    assert _members(client, headers) == {"Yemek": []}


@pytest.mark.parametrize("method", ["POST", "DELETE"])
def test_unknown_author_is_not_found(client, record_property, method):
    record_property("wi", "add-follow-groups#1.3")
    headers = _register(client)
    group_id = _group(client, headers)

    response = client.request(method, f"/api/user/groups/{group_id}/authors/nobody", headers=headers)

    assert response.status_code == 404
    assert response.json() == PROFILE_NOT_FOUND


def test_following_again_does_not_restore_membership(client, record_property):
    record_property("wi", "add-follow-groups#1.3")
    headers = _register(client)
    _followed_author(client, headers, "veli")
    for name in ("Yemek", "İş"):
        _added(client, headers, _group(client, headers, name), "veli")

    assert client.delete("/api/profiles/veli/follow", headers=headers).status_code == 200
    after_unfollow = _members(client, headers)
    _follow(client, headers, "veli")

    assert after_unfollow == {"Yemek": [], "İş": []}
    assert _members(client, headers) == {"Yemek": [], "İş": []}


@pytest.mark.parametrize("blocker", ["reader", "author"])
def test_blocking_in_either_direction_removes_the_membership(client, record_property, blocker):
    record_property("wi", "add-follow-groups#1.1")
    reader = _register(client, "reader")
    author = _followed_author(client, reader, "veli")
    _added(client, reader, _group(client, reader), "veli")

    headers, blocked = (reader, "veli") if blocker == "reader" else (author, "reader")
    assert client.post(f"/api/profiles/{blocked}/block", headers=headers).status_code == 200

    assert _members(client, reader) == {"Yemek": []}


# 1.4: grubun yazıları


def test_group_articles_are_published_ones_of_members_newest_first(committed, record_property):
    record_property("wi", "add-follow-groups#1.4")
    client, reader, names = committed["client"], committed["reader"], committed["names"]
    suffix = committed["suffix"]
    for role in ("x", "y"):
        _follow(client, reader, names[role])
    group_id = _group(client, reader)
    _added(client, reader, group_id, names["x"])
    a = _article(client, committed["x"], f"A {suffix}")
    _article(client, committed["y"], f"B {suffix}", tagList=[suffix])
    c = _article(client, committed["x"], f"C {suffix}")
    _article(client, committed["x"], f"taslak {suffix}", draft=True)
    _article(client, committed["x"], f"zamanlanmış {suffix}", publishAt=FUTURE)
    # Takip edilen etiket grubun yazılarına yazı eklemez.
    assert client.post(f"/api/tags/{suffix}/follow", headers=reader).status_code == 200

    everything = _articles(client, reader, group_id)
    page = _articles(client, reader, group_id, "?limit=1&offset=1")

    assert [article["slug"] for article in everything["articles"]] == [c, a]
    assert [article["slug"] for article in page["articles"]] == [a]
    assert everything["articlesCount"] == page["articlesCount"] == 2
    assert everything["group"] == {"id": group_id, "name": "Yemek", "authors": [names["x"]]}


def test_group_articles_look_like_the_article_list_for_the_viewer(client, record_property):
    record_property("wi", "add-follow-groups#1.4")
    headers = _register(client)
    writer = _followed_author(client, headers, "veli")
    slug = _article(client, writer, tagList=["gezi"])
    assert client.post(f"/api/articles/{slug}/favorite", headers=headers).status_code == 200
    group_id = _group(client, headers)
    _added(client, headers, group_id, "veli")
    expected = client.get("/api/articles?author=veli", headers=headers).json()["articles"]

    found = _articles(client, headers, group_id)["articles"]

    assert found == expected
    assert "body" not in found[0]


def test_group_articles_leave_out_deleted_ones(client, record_property):
    record_property("wi", "add-follow-groups#1.4")
    headers = _register(client)
    writer = _followed_author(client, headers, "veli")
    group_id = _group(client, headers)
    _added(client, headers, group_id, "veli")
    gone = _article(client, writer, "silinecek")
    _article(client, writer, "kalan")
    assert client.delete(f"/api/articles/{gone}", headers=writer).status_code == 204

    found = _articles(client, headers, group_id)

    assert _titles(found) == ["kalan"]
    assert found["articlesCount"] == 1


def test_group_articles_default_page_has_twenty_items(client, record_property):
    record_property("wi", "add-follow-groups#1.4")
    headers = _register(client)
    writer = _followed_author(client, headers, "veli")
    group_id = _group(client, headers)
    _added(client, headers, group_id, "veli")
    slugs = [_article(client, writer, f"makale {number}") for number in range(21)]

    first = _articles(client, headers, group_id)
    second = _articles(client, headers, group_id, "?offset=20")

    assert len(first["articles"]) == 20
    assert len(second["articles"]) == 1
    assert sorted(article["slug"] for article in first["articles"] + second["articles"]) == sorted(slugs)
    assert first["articlesCount"] == second["articlesCount"] == 21


@pytest.mark.parametrize(("field", "value"), [("limit", "-1"), ("limit", "abc"), ("offset", "-1")])
def test_group_articles_reject_invalid_pagination(client, record_property, field, value):
    record_property("wi", "add-follow-groups#1.4")
    headers = _register(client)
    group_id = _group(client, headers)

    response = client.get(f"/api/user/groups/{group_id}/articles?{field}={value}", headers=headers)

    assert response.status_code == 422
    assert response.json() == {"errors": {field: [INVALID]}}


def test_empty_group_has_no_articles(client, record_property):
    record_property("wi", "add-follow-groups#1.4")
    headers = _register(client)
    _article(client, _followed_author(client, headers, "veli"))
    _article(client, headers, "kendi yazım")
    group_id = _group(client, headers)

    found = _articles(client, headers, group_id)

    assert found == {"group": {"id": group_id, "name": "Yemek", "authors": []}, "articles": [], "articlesCount": 0}


def test_group_articles_hide_muted_authors_and_muted_tags(client, record_property):
    record_property("wi", "add-follow-groups#1.4")
    headers = _register(client)
    x = _followed_author(client, headers, "xavier")
    y = _followed_author(client, headers, "yasemin")
    group_id = _group(client, headers)
    for username in ("xavier", "yasemin"):
        _added(client, headers, group_id, username)
    _article(client, y, "A", tagList=["susturulan"])
    _article(client, y, "B")
    _article(client, x, "C")
    assert client.post("/api/profiles/xavier/mute", headers=headers).status_code == 200
    assert client.post("/api/tags/susturulan/mute", headers=headers).status_code == 200

    found = _articles(client, headers, group_id)

    assert _titles(found) == ["B"]
    assert found["articlesCount"] == 1
    assert _members(client, headers) == {"Yemek": ["xavier", "yasemin"]}


def test_personal_feed_is_not_narrowed_by_groups(client, record_property):
    record_property("wi", "add-follow-groups#1.4")
    headers = _register(client)
    x = _followed_author(client, headers, "xavier")
    y = _followed_author(client, headers, "yasemin")
    _article(client, x, "A")
    _article(client, y, "B")
    _added(client, headers, _group(client, headers), "xavier")

    feed = client.get("/api/articles/feed", headers=headers).json()

    assert sorted(_titles(feed)) == ["A", "B"]
    assert feed["articlesCount"] == 2
