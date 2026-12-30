"""`/api/articles` endpoint'leri."""
import re
from datetime import datetime, timezone

import pytest
from sqlalchemy import update

BLANK = ["can't be blank"]
INVALID = ["is invalid"]
NOT_FOUND = {"errors": {"article": ["not found"]}}
FORBIDDEN = {"errors": {"article": ["forbidden"]}}
ARTICLE = {
    "title": "How to train your dragon",
    "description": "Ever wonder how?",
    "body": "It takes a Jacobian",
    "tagList": ["dragons", "training"],
}
BAD_IDENTITY = pytest.mark.parametrize(
    ("headers", "message"),
    [
        ({}, "is missing"),
        ({"Authorization": "Token abc.def.ghi"}, "is invalid"),
    ],
    ids=["no-header", "bad-token"],
)


def _register(client, username="jake"):
    """Kullanıcıyı kaydeder ve `Authorization` header'ını döner."""
    user = {"username": username, "email": f"{username}@jake.jake", "password": "jakejake"}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _create(client, headers, **changes):
    response = client.post("/api/articles", headers=headers, json={"article": {**ARTICLE, **changes}})
    assert response.status_code == 201
    return response.json()["article"]


def _read(client, slug):
    response = client.get(f"/api/articles/{slug}")
    assert response.status_code == 200
    return response.json()["article"]


def _put(client, headers, slug, **article):
    return client.put(f"/api/articles/{slug}", headers=headers, json={"article": article})


def _time(value):
    assert "T" in value
    return datetime.fromisoformat(value)


# 1.4: oluşturma ve okuma


def test_post_article_returns_created_article(client, record_property):
    record_property("wi", "add-articles#1.4")
    headers = _register(client)
    profile = {"bio": "I work at statefarm", "image": "https://example.com/jake.png"}
    assert client.put("/api/user", headers=headers, json={"user": profile}).status_code == 200

    article = _create(client, headers)

    slug = article.pop("slug")
    assert re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", slug)
    _time(article.pop("createdAt"))
    _time(article.pop("updatedAt"))
    assert type(article.pop("id")) is int
    assert article == {
        **ARTICLE,
        "draft": False,
        "publishAt": None,
        "commentsClosed": False,
        "pinned": False,
        "readLater": False,
        "readingProgress": 0,
        "series": None,
        "sources": [],
        "contentWarning": None,
        "favorited": False,
        "favoritesCount": 0,
        "author": {"username": "jake", **profile, "following": False},
    }


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Token abc.def.ghi"}], ids=["anonymous", "bad-token"])
def test_get_article_returns_stored_article_without_session(client, record_property, headers):
    record_property("wi", "add-articles#1.4")
    created = _create(client, _register(client), tagList=["c", "a", "c", "b"])

    response = client.get(f"/api/articles/{created['slug']}", headers=headers)

    assert response.status_code == 200
    assert response.json() == {"article": created}
    assert created["tagList"] == ["c", "a", "b"]
    assert created["author"] == {"username": "jake", "bio": None, "image": None, "following": False}


def test_get_missing_article_returns_not_found(client, record_property):
    record_property("wi", "add-articles#1.4")

    response = client.get("/api/articles/no-such-article")

    assert response.status_code == 404
    assert response.json() == NOT_FOUND


@BAD_IDENTITY
def test_post_article_checks_identity_before_fields(client, record_property, headers, message):
    record_property("wi", "add-articles#1.4")

    response = client.post("/api/articles", headers=headers, json={"article": {}})

    assert response.status_code == 401
    assert response.json() == {"errors": {"token": [message]}}


def test_post_article_rejects_invalid_fields(client, record_property):
    record_property("wi", "add-articles#1.4")
    headers = _register(client)

    response = client.post("/api/articles", headers=headers, json={"article": {"title": "", "body": 5}})

    assert response.status_code == 422
    assert response.json() == {"errors": {"title": BLANK, "description": BLANK, "body": INVALID}}


# 1.5: güncelleme ve silme


def _backdate(session, slug):
    """Zaman damgalarını geçmişe alır; böylece güncellemenin `updatedAt` etkisi saate bağlı olmadan görülür."""
    from conduit.models.article import Article

    past = datetime(2000, 1, 1, tzinfo=timezone.utc)
    session.execute(update(Article).where(Article.slug == slug).values(created_at=past, updated_at=past))
    session.commit()


def test_put_article_changes_only_sent_fields(client, session, record_property):
    record_property("wi", "add-articles#1.5")
    headers = _register(client)
    slug = _create(client, headers)["slug"]
    _backdate(session, slug)
    before = _read(client, slug)

    response = _put(client, headers, slug, body="yeni gövde")

    assert response.status_code == 200
    article = response.json()["article"]
    assert _time(article["updatedAt"]) > _time(before["updatedAt"])
    assert article == {**before, "body": "yeni gövde", "updatedAt": article["updatedAt"]}
    assert _read(client, slug) == article


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({"title": "Yeni başlık", "description": "Yeni açıklama"}, {"slug": "yeni-baslik"}),
        ({"tagList": []}, {}),
        ({"tagList": ["z", "dragons", "z"]}, {"tagList": ["z", "dragons"]}),
        ({}, {}),
    ],
    ids=["title-and-description", "clear-tags", "replace-tags", "empty"],
)
def test_put_article_stores_changes(client, record_property, changes, expected):
    record_property("wi", "add-articles#1.5")
    headers = _register(client)
    before = _create(client, headers)

    response = _put(client, headers, before["slug"], **changes)

    assert response.status_code == 200
    stored = _read(client, before["slug"])
    assert response.json() == {"article": stored}
    assert stored == {**before, **changes, **expected, "updatedAt": stored["updatedAt"]}


def test_put_article_with_invalid_fields_changes_nothing(client, record_property):
    record_property("wi", "add-articles#1.5")
    headers = _register(client)
    before = _create(client, headers)

    response = _put(client, headers, before["slug"], body="yeni", title="", tagList=None)

    assert response.status_code == 422
    assert response.json() == {"errors": {"title": BLANK, "tagList": INVALID}}
    assert _read(client, before["slug"]) == before


def test_delete_article_removes_it(client, record_property):
    record_property("wi", "add-articles#1.5")
    headers = _register(client)
    slug = _create(client, headers)["slug"]
    other_slug = _create(client, headers)["slug"]

    response = client.delete(f"/api/articles/{slug}", headers=headers)

    assert response.status_code == 204
    assert response.content == b""
    assert client.get(f"/api/articles/{slug}").status_code == 404
    assert client.get(f"/api/articles/{other_slug}").status_code == 200


@BAD_IDENTITY
@pytest.mark.parametrize("method", ["PUT", "DELETE"])
@pytest.mark.parametrize("exists", [True, False], ids=["existing", "missing"])
def test_change_checks_identity_first(client, record_property, method, exists, headers, message):
    record_property("wi", "add-articles#1.5")
    before = _create(client, _register(client)) if exists else None
    slug = before["slug"] if exists else "no-such-article"

    response = client.request(method, f"/api/articles/{slug}", headers=headers, json={"article": {"title": ""}})

    assert response.status_code == 401
    assert response.json() == {"errors": {"token": [message]}}
    if exists:
        assert _read(client, slug) == before


@pytest.mark.parametrize("method", ["PUT", "DELETE"])
def test_change_of_missing_article_returns_not_found_before_fields(client, record_property, method):
    record_property("wi", "add-articles#1.5")
    headers = _register(client)

    response = client.request(method, "/api/articles/no-such-article", headers=headers, json={"article": {"title": ""}})

    assert response.status_code == 404
    assert response.json() == NOT_FOUND


@pytest.mark.parametrize("method", ["PUT", "DELETE"])
@pytest.mark.parametrize("title", ["", "Yeni başlık"], ids=["invalid-fields", "valid-fields"])
def test_change_by_another_user_is_forbidden(client, record_property, method, title):
    record_property("wi", "add-articles#1.5")
    before = _create(client, _register(client))
    other = _register(client, "other")

    response = client.request(
        method, f"/api/articles/{before['slug']}", headers=other, json={"article": {"title": title}}
    )

    assert response.status_code == 403
    assert response.json() == FORBIDDEN
    assert _read(client, before["slug"]) == before
