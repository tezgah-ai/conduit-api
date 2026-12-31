"""Paylaşım linki: `.../share-link` yönetimi ve `GET /api/draft-links/{token}` ile okuma."""
import random
import re
from datetime import UTC, datetime

import pytest
from sqlalchemy import func, select, update

from conduit.models.article import Article
from conduit.models.read import ArticleRead
from conduit.models.reading_progress import ReadingProgress

PASSWORD = "jakejake"
FUTURE = "2099-01-15T12:30:00Z"
# Zamanı gelmiş makalenin yayın zamanı.
DUE = datetime(2002, 1, 1, tzinfo=UTC)
TOKEN = re.compile(r"[A-Za-z0-9_-]{22,}")
ARTICLE_NOT_FOUND = {"errors": {"article": ["not found"]}}
LINK_NOT_FOUND = {"errors": {"shareLink": ["not found"]}}
FORBIDDEN = {"errors": {"article": ["forbidden"]}}
NOT_A_DRAFT = {"errors": {"draft": ["is invalid"]}}
METHODS = ["GET", "POST", "DELETE"]


def _register(client, username):
    user = {"username": username, "email": f"{username}@jake.jake", "password": PASSWORD}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _create(client, headers, title, **fields):
    article = {"title": title, "description": "d", "body": "b", "draft": True, **fields}
    response = client.post("/api/articles", headers=headers, json={"article": article})
    assert response.status_code == 201
    return response.json()["article"]["slug"]


def _update(client, headers, slug, **article):
    response = client.put(f"/api/articles/{slug}", headers=headers, json={"article": article})
    assert response.status_code == 200
    return response.json()["article"]


def _url(slug):
    return f"/api/articles/{slug}/share-link"


def _share(client, headers, slug):
    response = client.post(_url(slug), headers=headers)
    assert response.status_code == 200, response.text
    return response.json()["shareLink"]["token"]


def _current(client, headers, slug):
    response = client.get(_url(slug), headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def _read(client, token, headers=None):
    return client.get(f"/api/draft-links/{token}", headers=headers or {})


def _shared(client, token):
    response = _read(client, token)
    assert response.status_code == 200, response.text
    return response.json()["article"]


def _make_due(session, slug):
    session.execute(update(Article).where(Article.slug == slug).values(publish_at=DUE))
    session.commit()


@pytest.fixture
def people(client):
    """Yazar `ali` ve başka bir kullanıcı `veli`."""
    return {name: _register(client, name) for name in ("ali", "veli")}


# 1.2: token


def test_token_is_long_url_safe_and_different_for_every_draft(client, people, record_property):
    record_property("wi", "add-draft-share-link#1.2")

    tokens = [_share(client, people["ali"], _create(client, people["ali"], f"T{n}")) for n in range(5)]

    assert all(TOKEN.fullmatch(token) for token in tokens), tokens
    assert len(set(tokens)) == 5


def test_token_does_not_depend_on_the_seedable_random_module(client, people, record_property):
    record_property("wi", "add-draft-share-link#1.2")
    slugs = [_create(client, people["ali"], title) for title in ("A", "B")]
    state = random.getstate()
    tokens = []
    try:
        for slug in slugs:
            random.seed(1234)
            tokens.append(_share(client, people["ali"], slug))
    finally:
        random.setstate(state)

    assert tokens[0] != tokens[1]


# 1.3: yönetim endpoint'leri


def test_author_creates_reads_and_revokes_the_link(client, people, record_property):
    record_property("wi", "add-draft-share-link#1.3")
    ali = people["ali"]
    slug = _create(client, ali, "A")

    assert _current(client, ali, slug) == {"shareLink": None}
    token = _share(client, ali, slug)
    assert _share(client, ali, slug) == token
    assert _current(client, ali, slug) == {"shareLink": {"token": token}}
    for _ in range(2):
        assert client.delete(_url(slug), headers=ali).status_code == 204
    assert _current(client, ali, slug) == {"shareLink": None}
    assert _share(client, ali, slug) != token


def test_revoking_one_link_leaves_the_others(client, people, record_property):
    record_property("wi", "add-draft-share-link#1.3")
    ali = people["ali"]
    first, second = _create(client, ali, "A"), _create(client, ali, "B")
    _share(client, ali, first)
    kept = _share(client, ali, second)

    assert client.delete(_url(first), headers=ali).status_code == 204

    assert _current(client, ali, second) == {"shareLink": {"token": kept}}


@pytest.mark.parametrize("method", METHODS)
@pytest.mark.parametrize(
    ("headers", "message"),
    [({}, "is missing"), ({"Authorization": "Token abc.def.ghi"}, "is invalid")],
    ids=["no-token", "bad-token"],
)
def test_identity_is_checked_first(client, record_property, method, headers, message):
    record_property("wi", "add-draft-share-link#1.3")

    response = client.request(method, _url("no-such-article"), headers=headers)

    assert response.status_code == 401
    assert response.json() == {"errors": {"token": [message]}}


@pytest.mark.parametrize("method", METHODS)
@pytest.mark.parametrize("kind", ["unknown", "foreign-draft", "foreign-scheduled", "deleted"])
def test_invisible_article_is_not_found(client, people, record_property, method, kind):
    record_property("wi", "add-draft-share-link#1.3")
    ali = people["ali"]
    viewer = people["veli"]
    if kind == "unknown":
        slug = "no-such-article"
    else:
        fields = {"publishAt": FUTURE} if kind == "foreign-scheduled" else {}
        slug = _create(client, ali, "Gizli", **fields)
        if kind == "deleted":
            _share(client, ali, slug)
            assert client.delete(f"/api/articles/{slug}", headers=ali).status_code == 204
            viewer = ali

    response = client.request(method, _url(slug), headers=viewer)

    assert response.status_code == 404
    assert response.json() == ARTICLE_NOT_FOUND


@pytest.mark.parametrize("method", METHODS)
def test_foreign_published_article_is_forbidden(client, people, record_property, method):
    record_property("wi", "add-draft-share-link#1.3")
    slug = _create(client, people["ali"], "A", draft=False)

    response = client.request(method, _url(slug), headers=people["veli"])

    assert response.status_code == 403
    assert response.json() == FORBIDDEN


@pytest.mark.parametrize("kind", ["published", "due"])
def test_link_cannot_be_created_for_a_published_article(client, session, people, record_property, kind):
    record_property("wi", "add-draft-share-link#1.3")
    ali = people["ali"]
    if kind == "published":
        slug = _create(client, ali, "A", draft=False)
    else:
        slug = _create(client, ali, "A", publishAt=FUTURE)
        _make_due(session, slug)

    response = client.post(_url(slug), headers=ali)

    assert response.status_code == 422
    assert response.json() == NOT_A_DRAFT
    assert _current(client, ali, slug) == {"shareLink": None}


def test_link_of_a_published_article_can_still_be_read_and_revoked(client, people, record_property):
    record_property("wi", "add-draft-share-link#1.3")
    ali = people["ali"]
    slug = _create(client, ali, "A")
    token = _share(client, ali, slug)
    _update(client, ali, slug, draft=False)

    assert _current(client, ali, slug) == {"shareLink": {"token": token}}
    assert client.delete(_url(slug), headers=ali).status_code == 204
    assert _read(client, token).status_code == 404


# 1.5: linkle okuma


def test_link_returns_the_current_draft(client, people, record_property):
    record_property("wi", "add-draft-share-link#1.5")
    ali = people["ali"]
    slug = _create(client, ali, "Eski başlık", tagList=["go", "api"])
    token = _share(client, ali, slug)
    updated = _update(client, ali, slug, title="Yeni başlık", description="yeni açıklama", body="yeni gövde")

    article = _shared(client, token)

    for field in ("slug", "title", "description", "body", "tagList", "draft", "createdAt", "updatedAt"):
        assert article[field] == updated[field], field
    assert article["draft"] is True
    assert article["author"]["username"] == "ali"
    assert article["author"]["image"] == updated["author"]["image"]


def test_authorization_header_is_ignored(client, people, record_property):
    record_property("wi", "add-draft-share-link#1.5")
    token = _share(client, people["ali"], _create(client, people["ali"], "A"))
    anonymous = _read(client, token)

    for headers in ({"Authorization": "Token abc.def.ghi"}, {"Authorization": "garbage"},people["veli"]):
        response = _read(client, token, headers)
        assert response.status_code == 200, response.text
        assert response.json() == anonymous.json()
    assert anonymous.status_code == 200


@pytest.mark.parametrize("token", ["no-such-token", "a" * 1000, "abc%00def"], ids=["unknown", "long", "nul"])
def test_unrecognised_token_is_not_found(client, record_property, token):
    record_property("wi", "add-draft-share-link#1.5")

    response = _read(client, token)

    assert response.status_code == 404
    assert response.json() == LINK_NOT_FOUND


def test_revoked_token_is_not_found(client, people, record_property):
    record_property("wi", "add-draft-share-link#1.5")
    ali = people["ali"]
    slug = _create(client, ali, "A")
    old = _share(client, ali, slug)
    assert client.delete(_url(slug), headers=ali).status_code == 204
    new = _share(client, ali, slug)

    response = _read(client, old)

    assert response.status_code == 404
    assert response.json() == LINK_NOT_FOUND
    assert _shared(client, new)["slug"] == slug


def test_link_follows_the_article_through_publication_and_slug_change(client, people, record_property):
    record_property("wi", "add-draft-share-link#1.5")
    ali = people["ali"]
    slug = _create(client, ali, "Eski")
    token = _share(client, ali, slug)
    published = _update(client, ali, slug, title="Yeni", draft=False)

    article = _shared(client, token)

    assert article["draft"] is False
    assert article["slug"] == published["slug"] != slug


def test_due_draft_is_published_before_it_is_read_by_link(client, session, people, record_property):
    record_property("wi", "add-draft-share-link#1.5")
    slug = _create(client, people["ali"], "A", publishAt=FUTURE)
    token = _share(client, people["ali"], slug)
    _make_due(session, slug)

    article = _shared(client, token)

    assert article["draft"] is False
    assert datetime.fromisoformat(article["createdAt"].replace("Z", "+00:00")) == DUE


def test_deleted_article_is_not_found_until_restored(client, people, record_property):
    record_property("wi", "add-draft-share-link#1.5")
    ali = people["ali"]
    slug = _create(client, ali, "A")
    token = _share(client, ali, slug)
    assert client.delete(f"/api/articles/{slug}", headers=ali).status_code == 204

    response = _read(client, token)

    assert response.status_code == 404
    assert response.json() == LINK_NOT_FOUND
    assert client.post(f"/api/user/deleted-articles/{slug}/restore", headers=ali).status_code == 200
    assert _shared(client, token)["slug"] == slug


def test_link_of_a_deleted_account_is_not_found(client, people, record_property):
    record_property("wi", "add-draft-share-link#1.5")
    token = _share(client, people["ali"], _create(client, people["ali"], "A"))
    body = {"user": {"password": PASSWORD}}
    assert client.request("DELETE", "/api/user", headers=people["ali"], json=body).status_code == 204

    response = _read(client, token)

    assert response.status_code == 404
    assert response.json() == LINK_NOT_FOUND


# keep-warning-acceptance-after-publish 1.1: linkle okuma yazının değişmeyen kimliğini verir


@pytest.mark.parametrize("publishing", ["manual", "scheduled"])
def test_link_returns_the_article_id_before_and_after_publication(
    client, session, people, record_property, publishing
):
    record_property("wi", "keep-warning-acceptance-after-publish#1.1")
    ali = people["ali"]
    fields = {"publishAt": FUTURE} if publishing == "scheduled" else {}
    # İki taslak: her link kendi yazısının kimliğini vermelidir.
    drafts = []
    for title in ("Birinci", "İkinci"):
        article = {"title": title, "description": "d", "body": "b", "draft": True, **fields}
        response = client.post("/api/articles", headers=ali, json={"article": article})
        assert response.status_code == 201
        created = response.json()["article"]
        drafts.append((created["slug"], created["id"], _share(client, ali, created["slug"])))

    before = [_shared(client, token) for _, _, token in drafts]
    for slug, _, _ in drafts:
        if publishing == "scheduled":
            _make_due(session, slug)
        else:
            _update(client, ali, slug, title=f"Yayımlanan {slug}", draft=False)
    after = [_shared(client, token) for _, _, token in drafts]

    ids = [article_id for _, article_id, _ in drafts]
    assert [article["draft"] for article in before + after] == [True, True, False, False]
    assert [article.get("id") for article in before] == ids
    assert [article.get("id") for article in after] == ids
    assert all(type(article["id"]) is int for article in before + after)


# 1.6: header'lar ve yazmayan okuma


@pytest.mark.parametrize("draft", [True, False], ids=["draft", "published"])
def test_link_response_is_not_indexed_or_stored(client, people, record_property, draft):
    record_property("wi", "add-draft-share-link#1.6")
    ali = people["ali"]
    slug = _create(client, ali, "A")
    token = _share(client, ali, slug)
    if not draft:
        _update(client, ali, slug, draft=False)

    response = _read(client, token)

    assert response.status_code == 200, response.text
    assert "noindex" in response.headers["X-Robots-Tag"]
    assert "no-store" in response.headers["Cache-Control"]


def test_reading_by_link_records_no_read_or_progress(client, session, people, record_property):
    record_property("wi", "add-draft-share-link#1.6")
    ali = people["ali"]
    slug = _create(client, ali, "A")
    token = _share(client, ali, slug)
    _update(client, ali, slug, draft=False)

    for headers in (None, people["veli"]):
        assert _read(client, token, headers).status_code == 200

    for model in (ArticleRead, ReadingProgress):
        assert session.scalar(select(func.count()).select_from(model)) == 0, model.__name__
