"""Zamanlanmış yayın: `publishAt` doğrulaması, zamanlama, iptal ve zamanı gelen makale."""
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import delete, update

from conduit.models.article import Article

INVALID = ["is invalid"]
BLANK = ["can't be blank"]
BAD_PUBLISH_AT = {"errors": {"publishAt": INVALID}}
NOT_FOUND = {"errors": {"article": ["not found"]}}
EMPTY = {"articles": [], "articlesCount": 0}
VALID = {"title": "t", "description": "d", "body": "b"}

FUTURE = "2099-01-15T12:30:00Z"
LATER = "2099-06-01T08:00:00Z"
PAST = "2020-01-01T00:00:00Z"
# Zamanı gelmiş makalenin yayın zamanı.
DUE = datetime(2002, 1, 1, tzinfo=timezone.utc)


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


def _post(client, headers, **article):
    return client.post("/api/articles", headers=headers, json={"article": {**VALID, **article}})


def _create(client, headers, **article):
    response = _post(client, headers, **article)
    assert response.status_code == 201
    return response.json()["article"]


def _scheduled(client, headers, **article):
    created = _create(client, headers, **{"publishAt": FUTURE, **article})
    assert created["draft"] is True
    return created


def _put(client, headers, slug, **article):
    return client.put(f"/api/articles/{slug}", headers=headers, json={"article": article})


def _get(client, path, headers=None, **params):
    response = client.get(path, headers=headers or {}, params=params)
    assert response.status_code == 200
    return response.json()


def _read(client, slug, headers=None):
    return _get(client, f"/api/articles/{slug}", headers)["article"]


def _titles(body):
    return [article["title"] for article in body["articles"]]


def _set_values(session, slug, **values):
    session.execute(update(Article).where(Article.slug == slug).values(**values))
    session.commit()


def _make_due(session, slug, publish_at=DUE):
    """Zamanlanmış makalenin yayın zamanını geçmişe alır; test gerçek zamanı beklemez."""
    before = datetime(1999, 1, 1, tzinfo=timezone.utc)
    _set_values(session, slug, draft=True, publish_at=publish_at, created_at=before, updated_at=before)


def _due(client, session, headers, **article):
    slug = _scheduled(client, headers, **article)["slug"]
    _make_due(session, slug)
    return slug


def _assert_published_at_due(article):
    assert article["draft"] is False
    assert article["publishAt"] is None
    assert datetime.fromisoformat(article["createdAt"]) == DUE
    assert datetime.fromisoformat(article["updatedAt"]) == DUE


# 1.2: `publishAt` doğrulaması


@pytest.mark.parametrize(
    "value",
    [
        PAST,
        "2099-01-01T10:00:00",
        "2099-01-01",
        "10:00:00Z",
        "2099-13-01T10:00:00Z",
        "yarın",
        "",
        5,
        True,
        [],
        {},
    ],
)
def test_post_rejects_invalid_publish_at(client, record_property, value):
    record_property("wi", "add-scheduled-publishing#1.2")
    headers = _register(client)

    response = _post(client, headers, publishAt=value)

    assert response.status_code == 422
    assert response.json() == BAD_PUBLISH_AT
    assert _get(client, "/api/articles/drafts", headers) == EMPTY
    assert _get(client, "/api/articles") == EMPTY


def test_publish_at_is_compared_as_an_instant_not_as_wall_clock(client, record_property):
    record_property("wi", "add-scheduled-publishing#1.2")
    headers = _register(client)
    # Duvar saati ileride görünür ama an geçmiştedir.
    past = (datetime.now(timezone.utc) - timedelta(hours=1)).astimezone(timezone(timedelta(hours=3)))

    response = _post(client, headers, publishAt=past.isoformat(timespec="seconds"))

    assert response.status_code == 422
    assert response.json() == BAD_PUBLISH_AT


def test_publish_at_error_is_reported_with_other_field_errors(client, record_property):
    record_property("wi", "add-scheduled-publishing#1.2")
    headers = _register(client)

    response = _post(client, headers, title="", publishAt="yarın")

    assert response.status_code == 422
    assert response.json() == {"errors": {"title": BLANK, "publishAt": INVALID}}


def test_post_rejects_publish_at_with_draft_false(client, record_property):
    record_property("wi", "add-scheduled-publishing#1.2")
    headers = _register(client)

    response = _post(client, headers, draft=False, publishAt=FUTURE)

    assert response.status_code == 422
    assert response.json() == BAD_PUBLISH_AT
    assert _get(client, "/api/articles") == EMPTY


@pytest.mark.parametrize(
    "changes",
    [
        {"publishAt": PAST},
        {"publishAt": "2099-01-01T10:00:00"},
        {"publishAt": ""},
        {"publishAt": LATER, "draft": False},
    ],
    ids=["past", "no-timezone", "empty", "draft-false"],
)
def test_rejected_put_keeps_schedule_and_fields(client, record_property, changes):
    record_property("wi", "add-scheduled-publishing#1.2")
    headers = _register(client)
    before = _scheduled(client, headers)

    response = _put(client, headers, before["slug"], body="yeni", **changes)

    assert response.status_code == 422
    assert response.json() == BAD_PUBLISH_AT
    assert _read(client, before["slug"], headers) == before


@pytest.mark.parametrize("state", ["published", "due"])
def test_put_rejects_publish_at_on_published_article(client, session, record_property, state):
    record_property("wi", "add-scheduled-publishing#1.2")
    headers = _register(client)
    slug = _create(client, headers)["slug"] if state == "published" else _due(client, session, headers)
    before = _read(client, slug)

    response = _put(client, headers, slug, body="yeni", publishAt=FUTURE)

    assert response.status_code == 422
    assert response.json() == BAD_PUBLISH_AT
    assert _read(client, slug) == before


@pytest.mark.parametrize("state", ["published", "due"])
def test_put_null_publish_at_on_published_article_is_accepted(client, session, record_property, state):
    record_property("wi", "add-scheduled-publishing#1.2")
    headers = _register(client)
    slug = _create(client, headers)["slug"] if state == "published" else _due(client, session, headers)
    before = _read(client, slug)

    response = _put(client, headers, slug, publishAt=None)

    assert response.status_code == 200
    article = response.json()["article"]
    assert article["draft"] is False
    assert article.get("publishAt", "missing") is None
    assert article["createdAt"] == before["createdAt"]


# 1.3: zamanlama, değiştirme, iptal ve hemen yayımlama


@pytest.mark.parametrize(
    ("sent", "stored"),
    [("2099-01-15T15:30:00+03:00", FUTURE), ("2099-01-15T07:30:00-05:00", FUTURE), (FUTURE, FUTURE)],
    ids=["positive-offset", "negative-offset", "utc"],
)
@pytest.mark.parametrize("extra", [{}, {"draft": True}], ids=["draft-omitted", "draft-true"])
def test_post_with_future_publish_at_creates_scheduled_draft(client, record_property, sent, stored, extra):
    record_property("wi", "add-scheduled-publishing#1.3")
    headers = _register(client)

    created = _create(client, headers, publishAt=sent, **extra)

    assert created["draft"] is True
    assert created["publishAt"] == stored
    assert _read(client, created["slug"], headers) == created


@pytest.mark.parametrize(
    ("extra", "draft"),
    [({}, False), ({"draft": True}, True), ({"draft": False}, False)],
    ids=["draft-omitted", "draft-true", "draft-false"],
)
def test_null_publish_at_does_not_schedule(client, record_property, extra, draft):
    record_property("wi", "add-scheduled-publishing#1.3")
    headers = _register(client)

    created = _create(client, headers, publishAt=None, **extra)

    assert created["draft"] is draft
    assert created.get("publishAt", "missing") is None


@pytest.mark.parametrize("initial", [{"draft": True}, {"publishAt": FUTURE}], ids=["plain-draft", "reschedule"])
def test_put_publish_at_schedules_draft(client, record_property, initial):
    record_property("wi", "add-scheduled-publishing#1.3")
    headers = _register(client)
    slug = _create(client, headers, **initial)["slug"]

    response = _put(client, headers, slug, publishAt=LATER)

    assert response.status_code == 200
    article = response.json()["article"]
    assert article["draft"] is True
    assert article["publishAt"] == LATER
    assert _read(client, slug, headers) == article


@pytest.mark.parametrize("extra", [{}, {"draft": True}], ids=["draft-omitted", "draft-true"])
def test_put_null_publish_at_cancels_schedule(client, record_property, extra):
    record_property("wi", "add-scheduled-publishing#1.3")
    headers = _register(client)
    slug = _scheduled(client, headers)["slug"]

    response = _put(client, headers, slug, publishAt=None, **extra)

    assert response.status_code == 200
    article = response.json()["article"]
    assert article["draft"] is True
    assert article["publishAt"] is None
    assert _read(client, slug, headers) == article
    assert client.get(f"/api/articles/{slug}").status_code == 404


@pytest.mark.parametrize("changes", [{"body": "yeni"}, {"body": "yeni", "draft": True}], ids=["body", "draft-true"])
def test_put_without_publish_at_keeps_schedule(client, record_property, changes):
    record_property("wi", "add-scheduled-publishing#1.3")
    headers = _register(client)
    slug = _scheduled(client, headers)["slug"]

    response = _put(client, headers, slug, **changes)

    assert response.status_code == 200
    article = response.json()["article"]
    assert article["body"] == "yeni"
    assert article["draft"] is True
    assert article["publishAt"] == FUTURE


@pytest.mark.parametrize("extra", [{}, {"publishAt": None}], ids=["draft-false", "draft-false-and-null"])
def test_put_draft_false_publishes_scheduled_article_now(client, record_property, extra):
    record_property("wi", "add-scheduled-publishing#1.3")
    headers = _register(client)
    slug = _scheduled(client, headers)["slug"]
    started = datetime.now(timezone.utc)

    response = _put(client, headers, slug, draft=False, **extra)

    assert response.status_code == 200
    article = response.json()["article"]
    assert article["draft"] is False
    assert article["publishAt"] is None
    assert started <= datetime.fromisoformat(article["createdAt"]) <= datetime.now(timezone.utc)
    assert article["updatedAt"] == article["createdAt"]
    assert _read(client, slug) == article


# 1.4: zamanı gelmemiş makale taslaktır; zamanı gelen yayımlanmıştır


def test_pending_article_follows_draft_visibility(client, record_property):
    record_property("wi", "add-scheduled-publishing#1.4")
    author, reader = _register(client), _register(client, "reader")
    assert client.post("/api/profiles/jake/follow", headers=reader).status_code == 200
    slug = _scheduled(client, author, tagList=["hidden"])["slug"]

    for method, suffix in [("GET", ""), ("POST", "/favorite"), ("GET", "/comments")]:
        response = client.request(method, f"/api/articles/{slug}{suffix}", headers=reader)
        assert response.status_code == 404
        assert response.json() == NOT_FOUND
    assert _get(client, "/api/articles", reader) == EMPTY
    assert _get(client, "/api/articles/feed", reader) == EMPTY
    assert _get(client, "/api/tags") == {"tags": [], "tagCounts": {}}
    assert _get(client, "/api/articles/drafts", author)["articlesCount"] == 1


@pytest.mark.parametrize("viewer", ["anonymous", "author", "other"])
def test_due_article_is_read_as_published(client, session, record_property, viewer):
    record_property("wi", "add-scheduled-publishing#1.4")
    viewers = {"anonymous": {}, "author": _register(client), "other": _register(client, "other")}
    slug = _due(client, session, viewers["author"])

    article = _read(client, slug, viewers[viewer])

    _assert_published_at_due(article)


@pytest.mark.parametrize("params", [{}, {"author": "jake"}, {"tag": "t1"}], ids=["all", "author", "tag"])
def test_due_article_is_listed_as_published(client, session, record_property, params):
    record_property("wi", "add-scheduled-publishing#1.4")
    _due(client, session, _register(client), tagList=["t1"])

    body = _get(client, "/api/articles", **params)

    assert body["articlesCount"] == 1
    _assert_published_at_due(body["articles"][0])


def test_due_article_appears_in_feed_tags_and_leaves_drafts(client, session, record_property):
    record_property("wi", "add-scheduled-publishing#1.4")
    author, reader = _register(client), _register(client, "reader")
    assert client.post("/api/profiles/jake/follow", headers=reader).status_code == 200
    _due(client, session, author, tagList=["t1"])

    feed = _get(client, "/api/articles/feed", reader)

    assert feed["articlesCount"] == 1
    _assert_published_at_due(feed["articles"][0])
    assert _get(client, "/api/tags") == {"tags": ["t1"], "tagCounts": {"t1": 1}}
    assert _get(client, "/api/articles/drafts", author) == EMPTY


def test_due_article_is_ordered_by_publish_time(client, session, record_property):
    record_property("wi", "add-scheduled-publishing#1.4")
    author, reader = _register(client), _register(client, "reader")
    assert client.post("/api/profiles/jake/follow", headers=reader).status_code == 200
    _due(client, session, author, title="A")
    for title, year in [("B", 2001), ("C", 2003)]:
        slug = _create(client, author, title=title)["slug"]
        _set_values(session, slug, created_at=datetime(year, 1, 1, tzinfo=timezone.utc))

    for path, headers in [("/api/articles", {}), ("/api/articles/feed", reader)]:
        assert _titles(_get(client, path, headers)) == ["C", "A", "B"]
        page = _get(client, path, headers, limit=1, offset=1)
        assert _titles(page) == ["A"]
        assert page["articlesCount"] == 3


def test_due_article_can_be_favorited_and_commented(client, session, record_property):
    record_property("wi", "add-scheduled-publishing#1.4")
    author, reader = _register(client), _register(client, "reader")
    slug = _due(client, session, author)

    favorited = client.post(f"/api/articles/{slug}/favorite", headers=reader)

    assert favorited.status_code == 200
    _assert_published_at_due(favorited.json()["article"])
    assert _get(client, "/api/articles", favorited="reader")["articlesCount"] == 1
    unfavorited = client.delete(f"/api/articles/{slug}/favorite", headers=reader)
    assert unfavorited.status_code == 200
    _assert_published_at_due(unfavorited.json()["article"])
    added = client.post(f"/api/articles/{slug}/comments", headers=reader, json={"comment": {"body": "x"}})
    assert added.status_code == 201
    assert len(_get(client, f"/api/articles/{slug}/comments")["comments"]) == 1
    comment_id = added.json()["comment"]["id"]
    assert client.delete(f"/api/articles/{slug}/comments/{comment_id}", headers=reader).status_code == 204


@pytest.mark.parametrize("changes", [{"body": "yeni"}, {"draft": False}], ids=["body", "draft-false"])
def test_update_of_due_article_keeps_publish_time_as_created_at(client, session, record_property, changes):
    record_property("wi", "add-scheduled-publishing#1.4")
    headers = _register(client)
    slug = _due(client, session, headers)

    response = _put(client, headers, slug, **changes)

    assert response.status_code == 200
    article = response.json()["article"]
    assert article["draft"] is False
    assert article["publishAt"] is None
    assert datetime.fromisoformat(article["createdAt"]) == DUE
    assert _read(client, slug) == article


def test_due_article_cannot_become_draft(client, session, record_property):
    record_property("wi", "add-scheduled-publishing#1.4")
    headers = _register(client)
    slug = _due(client, session, headers)

    response = _put(client, headers, slug, draft=True)

    assert response.status_code == 422
    assert response.json() == {"errors": {"draft": INVALID}}
    _assert_published_at_due(_read(client, slug))


@pytest.mark.parametrize("method", ["PUT", "DELETE"])
def test_change_of_due_article_by_another_user_is_forbidden(client, session, record_property, method):
    record_property("wi", "add-scheduled-publishing#1.4")
    author, other = _register(client), _register(client, "other")
    slug = _due(client, session, author)

    response = client.request(method, f"/api/articles/{slug}", headers=other, json={"article": {"body": "x"}})

    assert response.status_code == 403
    assert response.json() == {"errors": {"article": ["forbidden"]}}


# 1.5: cevaplardaki `publishAt`


def test_published_article_responses_carry_null_publish_at(client, record_property):
    record_property("wi", "add-scheduled-publishing#1.5")
    author, reader = _register(client), _register(client, "reader")
    assert client.post("/api/profiles/jake/follow", headers=reader).status_code == 200
    created = _create(client, author)
    slug = created["slug"]

    articles = [
        created,
        _read(client, slug),
        _put(client, author, slug, body="yeni").json()["article"],
        client.post(f"/api/articles/{slug}/favorite", headers=reader).json()["article"],
        client.delete(f"/api/articles/{slug}/favorite", headers=reader).json()["article"],
        _get(client, "/api/articles")["articles"][0],
        _get(client, "/api/articles/feed", reader)["articles"][0],
    ]

    assert [article.get("publishAt", "missing") for article in articles] == [None] * len(articles)


def test_draft_list_items_carry_publish_at(client, session, record_property):
    record_property("wi", "add-scheduled-publishing#1.5")
    headers = _register(client)
    scheduled = _scheduled(client, headers, title="Zamanlı")["slug"]
    plain = _create(client, headers, title="Taslak", draft=True)["slug"]
    _set_values(session, scheduled, updated_at=datetime(2002, 1, 1, tzinfo=timezone.utc))
    _set_values(session, plain, updated_at=datetime(2001, 1, 1, tzinfo=timezone.utc))

    body = _get(client, "/api/articles/drafts", headers)

    assert [article["publishAt"] for article in body["articles"]] == [FUTURE, None]
