"""Taslak makale: `draft` alanı, gizlilik, yayımlama ve `GET /api/articles/drafts`."""
from datetime import datetime, timezone

import pytest
from sqlalchemy import delete, update

from conduit.core.errors import ApiError
from conduit.models.article import Article

BLANK = ["can't be blank"]
INVALID = ["is invalid"]
NOT_FOUND = {"errors": {"article": ["not found"]}}
EMPTY = {"articles": [], "articlesCount": 0}
VALID = {"title": "t", "description": "d", "body": "b"}
BAD_TOKEN = {"Authorization": "Token abc.def.ghi"}


@pytest.fixture(autouse=True)
def no_articles(session):
    """Veritabanında önceden kalan makaleleri testin transaction'ı içinde kaldırır."""
    session.execute(delete(Article))
    session.commit()


def _register(client, username="jake"):
    """Kullanıcıyı kaydeder ve `Authorization` header'ını döner."""
    user = {"username": username, "email": f"{username}@jake.jake", "password": "jakejake"}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _create(client, headers, title="Başlık", tags=(), **changes):
    article = {"title": title, "description": "Açıklama", "body": "Gövde", "tagList": list(tags), **changes}
    response = client.post("/api/articles", headers=headers, json={"article": article})
    assert response.status_code == 201
    return response.json()["article"]


def _draft(client, headers, title="Taslak", tags=()):
    article = _create(client, headers, title, tags, draft=True)
    assert article["draft"] is True
    return article


def _read(client, slug, headers=None):
    response = client.get(f"/api/articles/{slug}", headers=headers or {})
    assert response.status_code == 200
    return response.json()["article"]


def _put(client, headers, slug, **article):
    return client.put(f"/api/articles/{slug}", headers=headers, json={"article": article})


def _get(client, path, headers=None, **params):
    response = client.get(path, headers=headers or {}, params=params)
    assert response.status_code == 200
    return response.json()


def _titles(body):
    return [article["title"] for article in body["articles"]]


def _set_times(session, slug, created, updated=None):
    """Zaman damgalarını verilen yıllara alır; böylece sıra ve değişim saate bağlı olmaz."""
    values = {
        "created_at": datetime(created, 1, 1, tzinfo=timezone.utc),
        "updated_at": datetime(updated or created, 1, 1, tzinfo=timezone.utc),
    }
    session.execute(update(Article).where(Article.slug == slug).values(**values))
    session.commit()


# 1.2: draft alanı, doğrulaması ve ayrılmış slug


@pytest.mark.parametrize(
    ("changes", "draft"),
    [({}, False), ({"draft": False}, False), ({"draft": True}, True)],
    ids=["omitted", "false", "true"],
)
def test_article_responses_carry_draft_flag(client, record_property, changes, draft):
    record_property("wi", "add-draft-articles#1.2")
    headers = _register(client)

    created = _create(client, headers, **changes)

    assert created["draft"] is draft
    assert _read(client, created["slug"], headers)["draft"] is draft


@pytest.mark.parametrize("value", [None, "true", "false", 0, 1, []])
def test_post_article_rejects_non_boolean_draft(client, record_property, value):
    record_property("wi", "add-draft-articles#1.2")
    headers = _register(client)

    response = client.post("/api/articles", headers=headers, json={"article": {**VALID, "draft": value}})

    assert response.status_code == 422
    assert response.json() == {"errors": {"draft": INVALID}}


@pytest.mark.parametrize("value", [None, "false", 0])
def test_put_article_rejects_non_boolean_draft_and_changes_nothing(client, record_property, value):
    record_property("wi", "add-draft-articles#1.2")
    headers = _register(client)
    before = _draft(client, headers)

    response = _put(client, headers, before["slug"], body="yeni", draft=value)

    assert response.status_code == 422
    assert response.json() == {"errors": {"draft": INVALID}}
    assert _read(client, before["slug"], headers) == before


@pytest.mark.parametrize("draft", [True, False], ids=["draft", "published"])
def test_validation_keeps_boolean_draft(record_property, draft):
    record_property("wi", "add-draft-articles#1.2")
    from conduit.services.validation import validate_article_create, validate_article_update

    created = validate_article_create({"article": {**VALID, "draft": draft}})

    assert created == {**VALID, "tagList": [], "draft": draft}
    assert validate_article_update({"article": {"draft": draft}}) == {"draft": draft}


def test_validation_reports_draft_with_other_field_errors(record_property):
    record_property("wi", "add-draft-articles#1.2")
    from conduit.services.validation import validate_article_update

    with pytest.raises(ApiError) as raised:
        validate_article_update({"article": {"title": "", "draft": "x"}})

    assert raised.value.status_code == 422
    assert raised.value.errors == {"title": BLANK, "draft": INVALID}


@pytest.mark.parametrize("draft", [True, False], ids=["draft", "published"])
def test_drafts_is_never_used_as_slug(client, record_property, draft):
    record_property("wi", "add-draft-articles#1.2")
    headers = _register(client)

    slugs = [_create(client, headers, "Drafts", draft=draft)["slug"] for _ in range(2)]

    assert "drafts" not in slugs
    assert len(set(slugs)) == 2


# 1.3: listeler, akış ve etiketler yalnızca yayımlanmış makaleleri kullanır


@pytest.mark.parametrize("viewer", ["anonymous", "author"])
@pytest.mark.parametrize("params", [{}, {"author": "jake"}, {"tag": "shared"}], ids=["all", "author", "tag"])
def test_list_and_count_skip_drafts(client, record_property, viewer, params):
    record_property("wi", "add-draft-articles#1.3")
    headers = _register(client)
    _create(client, headers, "A", tags=["shared"])
    _draft(client, headers, "B", tags=["shared"])

    body = _get(client, "/api/articles", headers if viewer == "author" else {}, **params)

    assert _titles(body) == ["A"]
    assert body["articlesCount"] == 1
    assert body["articles"][0]["draft"] is False


def test_feed_skips_drafts(client, record_property):
    record_property("wi", "add-draft-articles#1.3")
    author, reader = _register(client), _register(client, "reader")
    assert client.post("/api/profiles/jake/follow", headers=reader).status_code == 200
    _draft(client, author, "B")
    assert _get(client, "/api/articles/feed", reader) == EMPTY

    _create(client, author, "A")
    body = _get(client, "/api/articles/feed", reader)

    assert _titles(body) == ["A"]
    assert body["articlesCount"] == 1
    assert body["articles"][0]["draft"] is False


def test_tags_ignore_drafts(client, record_property):
    record_property("wi", "add-draft-articles#1.3")
    headers = _register(client)
    _create(client, headers, tags=["b"])
    _create(client, headers, tags=["a"])
    # Taslaklar sayılsaydı `b` öne geçer ve `hidden` listede görünürdü.
    _draft(client, headers, tags=["b", "hidden"])

    assert _get(client, "/api/tags", headers) == {"tags": ["a", "b"], "tagCounts": {"a": 1, "b": 1}}


# 1.4: taslak yazarı dışındakilere yoktur; favori ve yorum almaz


@pytest.mark.parametrize("viewer", ["anonymous", "bad-token", "other"])
def test_draft_is_readable_only_by_its_author(client, record_property, viewer):
    record_property("wi", "add-draft-articles#1.4")
    author = _register(client)
    viewers = {"anonymous": {}, "bad-token": BAD_TOKEN, "other": _register(client, "other")}
    draft = _draft(client, author)

    response = client.get(f"/api/articles/{draft['slug']}", headers=viewers[viewer])

    assert response.status_code == 404
    assert response.json() == NOT_FOUND
    assert _read(client, draft["slug"], author) == draft


@pytest.mark.parametrize(
    ("method", "article"),
    [("PUT", {"title": "", "draft": False}), ("PUT", {"title": "Yeni"}), ("DELETE", {})],
    ids=["put-invalid", "put-valid", "delete"],
)
def test_change_of_draft_by_another_user_is_not_found(client, record_property, method, article):
    record_property("wi", "add-draft-articles#1.4")
    author, other = _register(client), _register(client, "other")
    draft = _draft(client, author)

    response = client.request(method, f"/api/articles/{draft['slug']}", headers=other, json={"article": article})

    assert response.status_code == 404
    assert response.json() == NOT_FOUND
    assert _read(client, draft["slug"], author) == draft


def test_author_edits_and_deletes_draft(client, record_property):
    record_property("wi", "add-draft-articles#1.4")
    headers = _register(client)
    slug = _draft(client, headers)["slug"]

    edited = [_put(client, headers, slug, body="yeni gövde"), _put(client, headers, slug, draft=True)]

    for response in edited:
        assert response.status_code == 200
        assert response.json()["article"]["body"] == "yeni gövde"
        assert response.json()["article"]["draft"] is True
    assert client.delete(f"/api/articles/{slug}", headers=headers).status_code == 204
    assert client.get(f"/api/articles/{slug}", headers=headers).status_code == 404


@pytest.mark.parametrize("who", ["author", "other"])
@pytest.mark.parametrize(
    ("method", "suffix"),
    [
        ("POST", "favorite"),
        ("DELETE", "favorite"),
        ("POST", "comments"),
        ("GET", "comments"),
        ("DELETE", "comments/1"),
    ],
    ids=["favorite", "unfavorite", "add-comment", "list-comments", "delete-comment"],
)
def test_draft_has_no_favorites_or_comments(client, record_property, who, method, suffix):
    record_property("wi", "add-draft-articles#1.4")
    users = {"author": _register(client), "other": _register(client, "other")}
    slug = _draft(client, users["author"])["slug"]

    response = client.request(
        method, f"/api/articles/{slug}/{suffix}", headers=users[who], json={"comment": {"body": "x"}}
    )

    assert response.status_code == 404
    assert response.json() == NOT_FOUND


def test_draft_comments_are_not_found_without_token(client, record_property):
    record_property("wi", "add-draft-articles#1.4")
    slug = _draft(client, _register(client))["slug"]

    response = client.get(f"/api/articles/{slug}/comments")

    assert response.status_code == 404
    assert response.json() == NOT_FOUND


# 1.5: yayımlama


def test_publishing_sets_timestamps_to_publish_time(client, session, record_property):
    record_property("wi", "add-draft-articles#1.5")
    headers = _register(client)
    slug = _draft(client, headers)["slug"]
    _set_times(session, slug, 2000, 2001)

    response = _put(client, headers, slug, draft=False)

    assert response.status_code == 200
    article = response.json()["article"]
    assert article["draft"] is False
    assert article["slug"] == slug
    assert datetime.fromisoformat(article["createdAt"]) > datetime(2001, 1, 1, tzinfo=timezone.utc)
    assert article["updatedAt"] == article["createdAt"]
    assert _read(client, slug) == article


def test_published_draft_is_listed_first(client, session, record_property):
    record_property("wi", "add-draft-articles#1.5")
    headers = _register(client)
    slug = _draft(client, headers, "A")["slug"]
    _set_times(session, slug, 2000)
    _set_times(session, _create(client, headers, "B")["slug"], 2001)

    assert _put(client, headers, slug, draft=False).status_code == 200

    assert _titles(_get(client, "/api/articles", author="jake")) == ["A", "B"]


def test_draft_false_on_published_article_keeps_created_at(client, session, record_property):
    record_property("wi", "add-draft-articles#1.5")
    headers = _register(client)
    slug = _create(client, headers)["slug"]
    _set_times(session, slug, 2000)
    before = _read(client, slug)

    response = _put(client, headers, slug, draft=False)

    assert response.status_code == 200
    assert response.json()["article"]["draft"] is False
    assert response.json()["article"]["createdAt"] == before["createdAt"]


def test_published_article_cannot_become_draft(client, record_property):
    record_property("wi", "add-draft-articles#1.5")
    headers = _register(client)
    before = _create(client, headers)

    response = _put(client, headers, before["slug"], body="yeni", draft=True)

    assert response.status_code == 422
    assert response.json() == {"errors": {"draft": INVALID}}
    assert _read(client, before["slug"]) == before


def test_publishing_with_invalid_field_keeps_draft(client, record_property):
    record_property("wi", "add-draft-articles#1.5")
    headers = _register(client)
    before = _draft(client, headers)

    response = _put(client, headers, before["slug"], title="", draft=False)

    assert response.status_code == 422
    assert response.json() == {"errors": {"title": BLANK}}
    assert _read(client, before["slug"], headers) == before


# 1.6: taslak listesi


def test_drafts_lists_own_drafts_last_updated_first(client, session, record_property):
    record_property("wi", "add-draft-articles#1.6")
    headers, other = _register(client), _register(client, "other")
    first = _draft(client, headers, "A", tags=["dragons"])["slug"]
    second = _draft(client, headers, "B")["slug"]
    _create(client, headers, "Yayımlanmış")
    _draft(client, other, "Başkasının")
    _set_times(session, first, 2001, 2005)
    _set_times(session, second, 2002, 2003)

    body = _get(client, "/api/articles/drafts", headers)

    expected = [_read(client, slug, headers) for slug in (first, second)]
    for article in expected:
        del article["body"], article["sources"]
        article.pop("id", None)  # `id` yalnızca tek makale cevabındadır
    assert body == {"articles": expected, "articlesCount": 2}


def test_drafts_is_empty_without_drafts(client, record_property):
    record_property("wi", "add-draft-articles#1.6")
    headers = _register(client)
    _create(client, headers)

    assert _get(client, "/api/articles/drafts", headers) == EMPTY


@pytest.mark.parametrize(
    ("params", "titles"),
    [({"limit": 1}, ["C"]), ({"offset": 1}, ["B", "A"]), ({"limit": 1, "offset": 1}, ["B"]), ({"limit": 0}, [])],
    ids=["limit", "offset", "limit-and-offset", "zero-limit"],
)
def test_drafts_paginates_and_counts_all(client, session, record_property, params, titles):
    record_property("wi", "add-draft-articles#1.6")
    headers = _register(client)
    for title, year in [("A", 2001), ("B", 2002), ("C", 2003)]:
        _set_times(session, _draft(client, headers, title)["slug"], year)

    body = _get(client, "/api/articles/drafts", headers, **params)

    assert _titles(body) == titles
    assert body["articlesCount"] == 3


def test_drafts_returns_twenty_by_default(client, record_property):
    record_property("wi", "add-draft-articles#1.6")
    headers = _register(client)
    for number in range(21):
        _draft(client, headers, f"Taslak {number}")

    body = _get(client, "/api/articles/drafts", headers)

    assert len(body["articles"]) == 20
    assert body["articlesCount"] == 21


def test_drafts_rejects_invalid_pagination(client, record_property):
    record_property("wi", "add-draft-articles#1.6")
    headers = _register(client)

    response = client.get("/api/articles/drafts", headers=headers, params={"limit": "-1", "offset": "abc"})

    assert response.status_code == 422
    assert response.json() == {"errors": {"limit": INVALID, "offset": INVALID}}


@pytest.mark.parametrize(
    ("headers", "message"), [({}, "is missing"), (BAD_TOKEN, "is invalid")], ids=["anonymous", "bad-token"]
)
def test_drafts_requires_token_before_validating_params(client, record_property, headers, message):
    record_property("wi", "add-draft-articles#1.6")

    response = client.get("/api/articles/drafts", headers=headers, params={"limit": "abc"})

    assert response.status_code == 401
    assert response.json() == {"errors": {"token": [message]}}


# 1.7: yeni davranışların uçtan uca akışı


def test_draft_moves_from_drafts_to_public_list_when_published(client, record_property):
    record_property("wi", "add-draft-articles#1.7")
    headers = _register(client)
    slug = _draft(client, headers, "A", tags=["dragons"])["slug"]
    assert _titles(_get(client, "/api/articles/drafts", headers)) == ["A"]
    assert _get(client, "/api/articles") == EMPTY
    assert _get(client, "/api/tags") == {"tags": [], "tagCounts": {}}

    assert _put(client, headers, slug, draft=False).status_code == 200

    assert _get(client, "/api/articles/drafts", headers) == EMPTY
    assert _titles(_get(client, "/api/articles")) == ["A"]
    assert _get(client, "/api/tags") == {"tags": ["dragons"], "tagCounts": {"dragons": 1}}
    response = client.post(f"/api/articles/{slug}/favorite", headers=headers)
    assert response.status_code == 200
    assert response.json()["article"]["draft"] is False
