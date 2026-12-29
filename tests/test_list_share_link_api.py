"""Liste paylaşım linki: `/api/user/lists/{id}/share-link` yönetimi ve `GET /api/shared-lists/{token}` ile okuma.

Sıraya bakan testler gerçekten commit edilen veriyle çalışır: her request kendi transaction'ında olur ve
kayıt zamanları birbirinden farklıdır.
"""
import random
import re
import secrets

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select, update

from conduit.core.database import get_engine
from conduit.main import app
from conduit.models.article import Article
from conduit.models.user import User

PASSWORD = "jakejake"
TOKEN = re.compile(r"[A-Za-z0-9_-]{22,}")
LIST_NOT_FOUND = {"errors": {"list": ["not found"]}}
LINK_NOT_FOUND = {"errors": {"shareLink": ["not found"]}}
METHODS = ["GET", "POST", "DELETE"]


def _register(client, username):
    user = {"username": username, "email": f"{username}@jake.jake", "password": PASSWORD}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _article(client, headers, title, **fields):
    article = {"title": title, "description": "d", "body": "b", **fields}
    response = client.post("/api/articles", headers=headers, json={"article": article})
    assert response.status_code == 201
    return response.json()["article"]["slug"]


def _list(client, headers, name="Tatil", *slugs):
    response = client.post("/api/user/lists", headers=headers, json={"list": {"name": name}})
    assert response.status_code == 201
    list_id = response.json()["list"]["id"]
    for slug in slugs:
        _add(client, headers, list_id, slug)
    return list_id


def _add(client, headers, list_id, slug):
    assert client.post(f"/api/user/lists/{list_id}/articles/{slug}", headers=headers).status_code == 200


def _url(list_id):
    return f"/api/user/lists/{list_id}/share-link"


def _share(client, headers, list_id):
    response = client.post(_url(list_id), headers=headers)
    assert response.status_code == 200, response.text
    return response.json()["shareLink"]["token"]


def _current(client, headers, list_id):
    response = client.get(_url(list_id), headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def _revoke(client, headers, list_id):
    return client.delete(_url(list_id), headers=headers)


def _read(client, token, query="", headers=None):
    return client.get(f"/api/shared-lists/{token}{query}", headers=headers or {})


def _shared(client, token, query=""):
    response = _read(client, token, query)
    assert response.status_code == 200, response.text
    return response.json()


def _slugs(body):
    return [article["slug"] for article in body["articles"]]


@pytest.fixture
def people(client):
    """Liste sahibi `ali`, başka bir kullanıcı `veli` ve yazar `yazar`."""
    return {name: _register(client, name) for name in ("ali", "veli", "yazar")}


@pytest.fixture
def committed():
    """Commit edilen bir liste sahibi ve bir yazar; verileri sonda silinir."""
    suffix = secrets.token_hex(6)
    usernames = (f"share-owner-{suffix}", f"share-writer-{suffix}")
    client = TestClient(app)
    try:
        owner, writer = (_register(client, username) for username in usernames)
        yield {"client": client, "owner": owner, "writer": writer, "names": usernames, "suffix": suffix}
    finally:
        with get_engine().begin() as conn:
            ids = list(conn.scalars(select(User.id).where(User.username.in_(usernames))))
            conn.execute(delete(Article).where(Article.author_id.in_(ids)))
            conn.execute(delete(User).where(User.id.in_(ids)))


# 1.2: yönetim endpoint'leri ve token


def test_owner_creates_and_reads_the_same_link(client, people, record_property):
    record_property("wi", "add-reading-list-share-link#1.2")
    ali = people["ali"]
    list_id = _list(client, ali)

    assert _current(client, ali, list_id) == {"shareLink": None}
    created = client.post(_url(list_id), headers=ali)

    assert created.status_code == 200
    token = created.json()["shareLink"]["token"]
    assert created.json() == {"shareLink": {"token": token}}
    assert TOKEN.fullmatch(token), token
    assert _share(client, ali, list_id) == token
    assert _current(client, ali, list_id) == {"shareLink": {"token": token}}


def test_token_is_different_for_every_list(client, people, record_property):
    record_property("wi", "add-reading-list-share-link#1.2")
    ali = people["ali"]

    tokens = [_share(client, ali, _list(client, ali, f"liste {number}")) for number in range(5)]

    assert all(TOKEN.fullmatch(token) for token in tokens), tokens
    assert len(set(tokens)) == 5


def test_token_does_not_depend_on_the_seedable_random_module(client, people, record_property):
    record_property("wi", "add-reading-list-share-link#1.2")
    ali = people["ali"]
    list_ids = [_list(client, ali, name) for name in ("A", "B")]
    state = random.getstate()
    tokens = []
    try:
        for list_id in list_ids:
            random.seed(1234)
            tokens.append(_share(client, ali, list_id))
    finally:
        random.setstate(state)

    assert tokens[0] != tokens[1]


def test_revoke_is_repeatable_affects_only_that_list_and_a_new_link_is_different(client, people, record_property):
    record_property("wi", "add-reading-list-share-link#1.2")
    ali = people["ali"]
    holiday, work = _list(client, ali, "Tatil"), _list(client, ali, "İş")
    old, kept = _share(client, ali, holiday), _share(client, ali, work)

    responses = [_revoke(client, ali, holiday) for _ in range(2)]

    assert [response.status_code for response in responses] == [204, 204]
    assert _current(client, ali, holiday) == {"shareLink": None}
    assert _current(client, ali, work) == {"shareLink": {"token": kept}}
    assert _share(client, ali, holiday) != old


@pytest.mark.parametrize(
    ("headers", "message"),
    [({}, "is missing"), ({"Authorization": "Token abc.def.ghi"}, "is invalid")],
    ids=["no-header", "bad-token"],
)
@pytest.mark.parametrize("target", ["own", "abc"])
@pytest.mark.parametrize("method", METHODS)
def test_management_checks_identity_first(client, people, record_property, method, target, headers, message):
    record_property("wi", "add-reading-list-share-link#1.2")
    ali = people["ali"]
    list_id = _list(client, ali)
    token = _share(client, ali, list_id)

    response = client.request(method, _url(list_id if target == "own" else target), headers=headers)

    assert response.status_code == 401
    assert response.json() == {"errors": {"token": [message]}}
    assert _current(client, ali, list_id) == {"shareLink": {"token": token}}


@pytest.mark.parametrize("shared", [True, False], ids=["shared", "unshared"])
@pytest.mark.parametrize("method", METHODS)
def test_another_users_list_is_not_found_and_link_is_unchanged(client, people, record_property, method, shared):
    record_property("wi", "add-reading-list-share-link#1.2")
    ali = people["ali"]
    list_id = _list(client, ali)
    if shared:
        _share(client, ali, list_id)
    before = _current(client, ali, list_id)

    response = client.request(method, _url(list_id), headers=people["veli"])

    assert response.status_code == 404
    assert response.json() == LIST_NOT_FOUND
    assert _current(client, ali, list_id) == before


@pytest.mark.parametrize("list_id", ["abc", "-1", "0", "2147483648", "99999999999999999999"])
@pytest.mark.parametrize("method", METHODS)
def test_unknown_list_id_is_not_found(client, people, record_property, method, list_id):
    record_property("wi", "add-reading-list-share-link#1.2")

    response = client.request(method, _url(list_id), headers=people["ali"])

    assert response.status_code == 404
    assert response.json() == LIST_NOT_FOUND


# 1.3: oturumsuz okuma


def test_shared_list_gives_name_owner_headers_and_no_body(client, people, record_property):
    record_property("wi", "add-reading-list-share-link#1.3")
    ali = people["ali"]
    image = "https://example.com/ali.png"
    assert client.put("/api/user", headers=ali, json={"user": {"image": image}}).status_code == 200
    slug = _article(client, people["yazar"], "bir", tagList=["gezi"])
    token = _share(client, ali, _list(client, ali, "Tatil", slug))

    response = _read(client, token)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["list"]["name"] == "Tatil"
    assert body["list"]["owner"] == {"username": "ali", "image": image}
    assert _slugs(body) == [slug]
    assert body["articlesCount"] == 1
    assert "body" not in body["articles"][0]
    assert "noindex" in response.headers["X-Robots-Tag"]
    assert "no-store" in response.headers["Cache-Control"]


@pytest.mark.parametrize("viewer", [None, "ali", "veli", "bad-token"])
def test_shared_articles_look_like_the_anonymous_article_list(client, people, record_property, viewer):
    record_property("wi", "add-reading-list-share-link#1.3")
    ali = people["ali"]
    slug = _article(client, people["yazar"], "bir", tagList=["gezi"])
    # Sahibin ve öteki kullanıcının kendine özgü değerleri cevaba karışmamalıdır.
    for headers in (ali, people["veli"]):
        assert client.post(f"/api/articles/{slug}/favorite", headers=headers).status_code == 200
        assert client.post(f"/api/articles/{slug}/read-later", headers=headers).status_code == 200
        assert client.post("/api/profiles/yazar/follow", headers=headers).status_code == 200
    token = _share(client, ali, _list(client, ali, "Tatil", slug))
    expected = client.get("/api/articles?author=yazar").json()["articles"]
    headers = {**people, "bad-token": {"Authorization": "Token abc.def.ghi"}, None: {}}[viewer]

    response = _read(client, token, headers=headers)

    assert response.status_code == 200, response.text
    assert response.json()["articles"] == expected


def test_blocked_user_can_still_read_the_shared_list(client, people, record_property):
    record_property("wi", "add-reading-list-share-link#1.3")
    ali = people["ali"]
    slug = _article(client, people["yazar"], "bir")
    token = _share(client, ali, _list(client, ali, "Tatil", slug))
    assert client.post("/api/profiles/veli/block", headers=ali).status_code == 200

    response = _read(client, token, headers=people["veli"])

    assert response.status_code == 200, response.text
    assert _slugs(response.json()) == [slug]


def test_shared_articles_are_newest_added_first_like_the_owners_page(committed, record_property):
    record_property("wi", "add-reading-list-share-link#1.3")
    client, owner = committed["client"], committed["owner"]
    a, b, c = (_article(client, committed["writer"], f"{committed['suffix']} {name}") for name in "ABC")
    # Ekleme sırası yayın sırasından farklıdır.
    list_id = _list(client, owner, "Tatil", b, a, c)
    token = _share(client, owner, list_id)

    everything = _shared(client, token)
    page = _shared(client, token, "?limit=1&offset=1")

    assert _slugs(everything) == [c, a, b]
    assert _slugs(page) == [a]
    assert everything["articlesCount"] == page["articlesCount"] == 3


def test_shared_list_is_paginated_with_twenty_items_by_default(client, people, record_property):
    record_property("wi", "add-reading-list-share-link#1.3")
    ali = people["ali"]
    slugs = [_article(client, people["yazar"], f"makale {number}") for number in range(21)]
    token = _share(client, ali, _list(client, ali, "Tatil", *slugs))

    first = _shared(client, token)
    second = _shared(client, token, "?limit=20&offset=20")

    assert len(first["articles"]) == 20
    assert len(second["articles"]) == 1
    assert sorted(_slugs(first) + _slugs(second)) == sorted(slugs)
    assert first["articlesCount"] == second["articlesCount"] == 21


def test_shared_list_rejects_invalid_pagination(client, people, record_property):
    record_property("wi", "add-reading-list-share-link#1.3")
    ali = people["ali"]
    token = _share(client, ali, _list(client, ali))

    response = _read(client, token, "?limit=-1&offset=abc")

    assert response.status_code == 422
    assert response.json() == {"errors": {"limit": ["is invalid"], "offset": ["is invalid"]}}


def test_shared_list_shows_the_current_name_and_articles(client, people, record_property):
    record_property("wi", "add-reading-list-share-link#1.3")
    ali = people["ali"]
    old, new = (_article(client, people["yazar"], title) for title in ("eski", "yeni"))
    list_id = _list(client, ali, "Tatil", old)
    token = _share(client, ali, list_id)

    renamed = client.put(f"/api/user/lists/{list_id}", headers=ali, json={"list": {"name": "Yaz"}})
    assert renamed.status_code == 200
    _add(client, ali, list_id, new)
    assert client.delete(f"/api/user/lists/{list_id}/articles/{old}", headers=ali).status_code == 200
    body = _shared(client, token)

    assert body["list"]["name"] == "Yaz"
    assert _slugs(body) == [new]
    assert body["articlesCount"] == 1
    assert _current(client, ali, list_id) == {"shareLink": {"token": token}}


def test_deleted_article_is_hidden_until_restored(client, people, record_property):
    record_property("wi", "add-reading-list-share-link#1.3")
    ali, writer = people["ali"], people["yazar"]
    slug = _article(client, writer, "silinecek")
    token = _share(client, ali, _list(client, ali, "Tatil", slug))

    assert client.delete(f"/api/articles/{slug}", headers=writer).status_code == 204
    hidden = _shared(client, token)
    assert client.post(f"/api/user/deleted-articles/{slug}/restore", headers=writer).status_code == 200
    restored = _shared(client, token)

    assert (hidden["articles"], hidden["articlesCount"]) == ([], 0)
    assert (_slugs(restored), restored["articlesCount"]) == ([slug], 1)


def test_draft_article_is_not_shown(client, session, people, record_property):
    record_property("wi", "add-reading-list-share-link#1.3")
    ali = people["ali"]
    slug, kept = (_article(client, people["yazar"], title) for title in ("taslak olacak", "kalan"))
    token = _share(client, ali, _list(client, ali, "Tatil", slug, kept))
    session.execute(update(Article).where(Article.slug == slug).values(draft=True))
    session.commit()

    body = _shared(client, token)

    assert _slugs(body) == [kept]
    assert body["articlesCount"] == 1


@pytest.mark.parametrize("token", ["no-such-token", "a" * 1000, "%00"], ids=["unknown", "long", "nul"])
def test_unknown_token_is_not_found(client, record_property, token):
    record_property("wi", "add-reading-list-share-link#1.3")

    response = _read(client, token)

    assert response.status_code == 404
    assert response.json() == LINK_NOT_FOUND


@pytest.mark.parametrize("how", ["revoke", "list", "account"])
def test_token_stops_working(client, people, record_property, how):
    record_property("wi", "add-reading-list-share-link#1.3")
    ali = people["ali"]
    list_id = _list(client, ali)
    token = _share(client, ali, list_id)
    assert _read(client, token).status_code == 200

    if how == "revoke":
        deleted = _revoke(client, ali, list_id)
    elif how == "list":
        deleted = client.delete(f"/api/user/lists/{list_id}", headers=ali)
    else:
        deleted = client.request("DELETE", "/api/user", headers=ali, json={"user": {"password": PASSWORD}})
    assert deleted.status_code == 204
    response = _read(client, token)

    assert response.status_code == 404
    assert response.json() == LINK_NOT_FOUND


def test_old_token_stays_closed_after_sharing_again(client, people, record_property):
    record_property("wi", "add-reading-list-share-link#1.3")
    ali = people["ali"]
    list_id = _list(client, ali)
    old = _share(client, ali, list_id)
    assert _revoke(client, ali, list_id).status_code == 204

    new = _share(client, ali, list_id)

    assert _read(client, old).status_code == 404
    assert _shared(client, new)["list"]["name"] == "Tatil"


@pytest.mark.parametrize("method", ["POST", "PUT", "DELETE"])
def test_shared_list_address_is_read_only(client, people, record_property, method):
    record_property("wi", "add-reading-list-share-link#1.3")
    ali = people["ali"]
    slug = _article(client, people["yazar"], "bir")
    token = _share(client, ali, _list(client, ali, "Tatil", slug))

    response = client.request(method, f"/api/shared-lists/{token}", headers=ali, json={"list": {"name": "Yeni"}})

    assert response.status_code == 405
    body = _shared(client, token)
    assert (body["list"]["name"], _slugs(body)) == ("Tatil", [slug])
