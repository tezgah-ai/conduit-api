"""Kayıtlı arama bildirimi: `notify` ayarı, `PUT /api/user/saved-searches/{id}/notification` ve `search` bildirimi."""
import secrets
from datetime import UTC, datetime

import pytest
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from conduit.models.article import Article
from conduit.models.notification import Notification
from conduit.models.user import User

URL = "/api/user/saved-searches"
NOT_FOUND = {"errors": {"savedSearch": ["not found"]}}
INVALID_NOTIFY = {"errors": {"notify": ["is invalid"]}}
FUTURE = "2099-01-15T12:30:00Z"


def _word():
    """Başka bir testin verisiyle eşleşmeyen arama metni."""
    return f"u{secrets.token_hex(6)}"


def _register(client, username):
    user = {"username": username, "email": f"{username}@jake.jake", "password": "jakejake"}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _people(client, *names):
    return {name: _register(client, name) for name in names}


def _search(client, headers, q, name=None, **fields):
    body = {"savedSearch": {"name": name or q[:50], "q": q, **fields}}
    response = client.post(URL, headers=headers, json=body)
    assert response.status_code == 201, response.text
    return response.json()["savedSearch"]


def _set(client, headers, search_id, notify):
    body = {"savedSearch": {"notify": notify}}
    return client.put(f"{URL}/{search_id}/notification", headers=headers, json=body)


def _watch(client, headers, q, **fields):
    """Bildirimi açık bir arama kaydeder; id'sini döner."""
    search_id = _search(client, headers, q, **fields)["id"]
    response = _set(client, headers, search_id, True)
    assert response.status_code == 200, response.text
    return search_id


def _list(client, headers):
    response = client.get(URL, headers=headers)
    assert response.status_code == 200
    return response.json()["savedSearches"]


def _article(client, headers, title="başlık", **fields):
    article = {"title": title, "description": "d", "body": "b", **fields}
    response = client.post("/api/articles", headers=headers, json={"article": article})
    assert response.status_code == 201, response.text
    return response.json()["article"]["slug"]


def _update(client, headers, slug, **article):
    response = client.put(f"/api/articles/{slug}", headers=headers, json={"article": article})
    assert response.status_code == 200, response.text


def _notifications(client, headers):
    response = client.get("/api/notifications", headers=headers)
    assert response.status_code == 200
    return response.json()


def _types(client, headers):
    return [item["type"] for item in _notifications(client, headers)["notifications"]]


def _follow(client, headers, username):
    assert client.post(f"/api/profiles/{username}/follow", headers=headers).status_code == 200


def _make_due(session, slug):
    """Zamanlanmış makalenin yayın zamanını şimdiye alır; dönen değer yayın zamanıdır."""
    due = datetime.now(UTC)
    session.execute(update(Article).where(Article.slug == slug).values(publish_at=due))
    session.commit()
    return due


# 1.1: `notify` alanı


def test_new_search_has_notify_off_in_every_response(client, record_property):
    record_property("wi", "add-saved-search-alerts#1.1")
    ali = _register(client, "ali")
    word = _word()

    created = _search(client, ali, word, notify=True)

    assert created["notify"] is False
    assert [item["notify"] for item in _list(client, ali)] == [False]
    renamed = client.put(f"{URL}/{created['id']}", headers=ali, json={"savedSearch": {"name": "Yeni"}})
    assert renamed.json()["savedSearch"]["notify"] is False
    exported = client.get("/api/user/export", headers=ali).json()["savedSearches"]
    assert exported == [{"name": "Yeni", "q": word, "period": None, "sort": None, "notify": False}]


# 1.2: bildirim ayarı isteği


def test_notification_setting_changes_only_that_search(client, record_property):
    record_property("wi", "add-saved-search-alerts#1.2")
    ali = _register(client, "ali")
    first = _search(client, ali, "golang", "A", period="week", sort="favorites")
    second = _search(client, ali, "rust", "B")

    response = _set(client, ali, first["id"], True)

    assert response.status_code == 200
    assert response.json() == {"savedSearch": {**first, "notify": True}}
    assert _list(client, ali) == [{**first, "notify": True}, second]
    exported = client.get("/api/user/export", headers=ali).json()["savedSearches"]
    assert [item["notify"] for item in exported] == [True, False]

    closed = _set(client, ali, first["id"], False)

    assert closed.status_code == 200
    assert closed.json() == {"savedSearch": first}
    assert _list(client, ali) == [first, second]


def test_renaming_keeps_the_notification_setting(client, record_property):
    record_property("wi", "add-saved-search-alerts#1.2")
    ali = _register(client, "ali")
    search_id = _watch(client, ali, "golang")

    body = {"savedSearch": {"name": "Yeni", "notify": False}}
    response = client.put(f"{URL}/{search_id}", headers=ali, json=body)

    assert response.status_code == 200
    assert response.json()["savedSearch"]["notify"] is True
    assert [(item["name"], item["notify"]) for item in _list(client, ali)] == [("Yeni", True)]


@pytest.mark.parametrize(
    "body",
    [
        {"savedSearch": {"notify": "true"}},
        {"savedSearch": {"notify": 1}},
        {"savedSearch": {"notify": 0}},
        {"savedSearch": {"notify": None}},
        {"savedSearch": {}},
        {"savedSearch": True},
        {"notify": True},
        {},
        [],
        None,
    ],
    ids=["text", "one", "zero", "null", "missing", "not-object", "unwrapped", "empty", "list", "no-body"],
)
def test_non_boolean_notify_is_rejected_and_nothing_changes(client, record_property, body):
    record_property("wi", "add-saved-search-alerts#1.2")
    ali = _register(client, "ali")
    search = _search(client, ali, "golang")

    response = client.put(f"{URL}/{search['id']}/notification", headers=ali, json=body)

    assert response.status_code == 422
    assert response.json() == INVALID_NOTIFY
    assert _list(client, ali) == [search]


@pytest.mark.parametrize("value", [True, "true"], ids=["valid-body", "invalid-body"])
def test_ownership_is_checked_before_the_body(client, record_property, value):
    record_property("wi", "add-saved-search-alerts#1.2")
    people = _people(client, "ali", "veli")
    search = _search(client, people["ali"], "golang")

    response = _set(client, people["veli"], search["id"], value)

    assert response.status_code == 404
    assert response.json() == NOT_FOUND
    assert _list(client, people["ali"]) == [search]


@pytest.mark.parametrize("search_id", ["abc", "-1", "0", "2147483647", "2147483648"])
def test_notification_setting_of_unknown_id_is_not_found(client, record_property, search_id):
    record_property("wi", "add-saved-search-alerts#1.2")
    ali = _register(client, "ali")

    response = _set(client, ali, search_id, True)

    assert response.status_code == 404
    assert response.json() == NOT_FOUND


@pytest.mark.parametrize(
    ("headers", "message"),
    [({}, "is missing"), ({"Authorization": "Token abc.def.ghi"}, "is invalid")],
    ids=["no-token", "bad-token"],
)
def test_authentication_is_checked_first(client, record_property, headers, message):
    record_property("wi", "add-saved-search-alerts#1.2")

    response = client.put(f"{URL}/abc/notification", headers=headers, json={"savedSearch": {"notify": "x"}})

    assert response.status_code == 401
    assert response.json() == {"errors": {"token": [message]}}


# 1.3: `search` türü ve tek kayıt


def test_database_keeps_one_search_notification_per_recipient_and_article(client, session, record_property):
    record_property("wi", "add-saved-search-alerts#1.3")
    people = _people(client, "writer", "ali", "veli")
    slug = _article(client, people["writer"])
    ids = {name: session.scalar(select(User.id).where(User.username == name)) for name in people}
    article_id = session.scalar(select(Article.id).where(Article.slug == slug))

    def notification(recipient, actor="writer"):
        return Notification(recipient_id=ids[recipient], actor_id=ids[actor], type="search", article_id=article_id)

    session.add_all([notification("ali"), notification("veli")])
    session.commit()

    session.add(notification("ali", actor="veli"))
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()


# 1.4: yayımda eşleştirme


def _publish(client, session, writer, way, **fields):
    """Makaleyi `way` yoluyla yayımlar; `slug`'ını döner. Zamanlanmış yazı sonraki okumada yayımlanır."""
    if way == "direct":
        return _article(client, writer, **fields)
    if way == "draft":
        slug = _article(client, writer, draft=True, **fields)
        _update(client, writer, slug, draft=False)
        return slug
    slug = _article(client, writer, publishAt=FUTURE, **fields)
    _make_due(session, slug)
    return slug


WAYS = pytest.mark.parametrize("way", ["direct", "draft", "scheduled"])


@WAYS
def test_every_publishing_way_notifies_matching_search(client, session, record_property, way):
    record_property("wi", "add-saved-search-alerts#1.4")
    people = _people(client, "writer", "ali")
    word = _word()
    _watch(client, people["ali"], word)

    slug = _publish(client, session, people["writer"], way, title=f"Yazı {word.upper()}")

    body = _notifications(client, people["ali"])
    assert (body["notificationsCount"], body["unreadCount"]) == (1, 1)
    item = body["notifications"][0]
    assert item["type"] == "search"
    assert item["actor"]["username"] == "writer"
    assert item["article"] == {"slug": slug, "title": f"Yazı {word.upper()}"}


def test_scheduled_article_notification_has_publishing_time(client, session, record_property):
    record_property("wi", "add-saved-search-alerts#1.4")
    people = _people(client, "writer", "ali")
    word = _word()
    _watch(client, people["ali"], word)
    slug = _article(client, people["writer"], word, publishAt=FUTURE)
    assert _types(client, people["ali"]) == []

    due = _make_due(session, slug)

    item = _notifications(client, people["ali"])["notifications"][0]
    assert item["type"] == "search"
    assert datetime.fromisoformat(item["createdAt"]) == due


@pytest.mark.parametrize("field", ["description", "body", "tagList"])
def test_word_is_matched_in_every_searched_field(client, record_property, field):
    record_property("wi", "add-saved-search-alerts#1.4")
    people = _people(client, "writer", "ali")
    word = _word()
    _watch(client, people["ali"], word)
    value = f"önce {word.upper()} sonra"

    _article(client, people["writer"], **{field: [value] if field == "tagList" else value})

    assert _types(client, people["ali"]) == ["search"]


def test_every_word_of_the_query_must_match(client, record_property):
    record_property("wi", "add-saved-search-alerts#1.4")
    people = _people(client, "writer", "ali")
    first, second = _word(), _word()
    _watch(client, people["ali"], f"{first} {second}")

    _article(client, people["writer"], first)
    assert _types(client, people["ali"]) == []

    _article(client, people["writer"], second, body=first)
    assert _types(client, people["ali"]) == ["search"]


@pytest.mark.parametrize("special", ["%", "_"], ids=["percent", "underscore"])
def test_like_characters_in_the_query_are_plain_text(client, record_property, special):
    record_property("wi", "add-saved-search-alerts#1.4")
    people = _people(client, "writer", "ali")
    word = _word()
    _watch(client, people["ali"], f"{word}{special}z")

    _article(client, people["writer"], f"{word}az")
    assert _types(client, people["ali"]) == []

    _article(client, people["writer"], f"{word}{special}z")
    assert _types(client, people["ali"]) == ["search"]


def test_period_and_sort_do_not_exclude_a_new_article(client, record_property):
    record_property("wi", "add-saved-search-alerts#1.4")
    people = _people(client, "writer", "ali")
    word = _word()
    _watch(client, people["ali"], word, period="week", sort="favorites")

    _article(client, people["writer"], word)

    assert _types(client, people["ali"]) == ["search"]


def test_closed_search_and_draft_are_not_notified(client, record_property):
    record_property("wi", "add-saved-search-alerts#1.4")
    people = _people(client, "writer", "ali")
    watched, closed = _word(), _word()
    _watch(client, people["ali"], watched)
    _search(client, people["ali"], closed)

    _article(client, people["writer"], closed)
    _article(client, people["writer"], watched, draft=True)

    assert _types(client, people["ali"]) == []


def test_several_matching_searches_give_one_notification_per_user(client, record_property):
    record_property("wi", "add-saved-search-alerts#1.4")
    people = _people(client, "writer", "ali", "veli")
    first, second = _word(), _word()
    _watch(client, people["ali"], first)
    _watch(client, people["ali"], second)
    _watch(client, people["veli"], second)

    _article(client, people["writer"], f"{first} {second}")

    assert _types(client, people["ali"]) == ["search"]
    assert _types(client, people["veli"]) == ["search"]


@WAYS
def test_follower_gets_article_and_disabled_follower_gets_search(client, session, record_property, way):
    record_property("wi", "add-saved-search-alerts#1.4")
    people = _people(client, "writer", "ali", "veli")
    word = _word()
    for name in ("ali", "veli"):
        _follow(client, people[name], "writer")
        _watch(client, people[name], word)
    preferences = {"user": {"notificationPreferences": {"article": False}}}
    assert client.put("/api/user", headers=people["veli"], json=preferences).status_code == 200

    _publish(client, session, people["writer"], way, title=word)

    assert _types(client, people["ali"]) == ["article"]
    assert _types(client, people["veli"]) == ["search"]


def test_series_follower_gets_only_the_article_notification(client, record_property):
    record_property("wi", "add-saved-search-alerts#1.4")
    people = _people(client, "writer", "ali")
    word = _word()
    first = _article(client, people["writer"], "İlk", series="Go")
    response = client.post(f"/api/articles/{first}/series/follow", headers=people["ali"])
    assert response.status_code == 200
    _watch(client, people["ali"], word)

    _article(client, people["writer"], word, series="Go")

    assert _types(client, people["ali"]) == ["article"]


def test_own_article_and_blocks_in_both_directions_are_skipped(client, record_property):
    record_property("wi", "add-saved-search-alerts#1.4")
    people = _people(client, "writer", "ali", "ayse", "veli")
    word = _word()
    for name in people:
        _watch(client, people[name], word)
    assert client.post("/api/profiles/writer/block", headers=people["ali"]).status_code == 200
    assert client.post("/api/profiles/ayse/block", headers=people["writer"]).status_code == 200

    _article(client, people["writer"], word)

    for name in ("writer", "ali", "ayse"):
        assert _types(client, people[name]) == [], name
    assert _types(client, people["veli"]) == ["search"]


def test_updating_a_published_article_does_not_notify_again(client, record_property):
    record_property("wi", "add-saved-search-alerts#1.4")
    people = _people(client, "writer", "ali", "veli")
    first, second = _word(), _word()
    _watch(client, people["ali"], first)
    _watch(client, people["ali"], second)
    _watch(client, people["veli"], second)
    slug = _article(client, people["writer"], first)

    _update(client, people["writer"], slug, body=second)

    assert _types(client, people["ali"]) == ["search"]
    assert _types(client, people["veli"]) == []


# 1.5: ayar değişikliği ve silmeden önce zamanı gelen yazılar yayımlanır


@pytest.mark.parametrize("before", [True, False], ids=["was-on", "was-off"])
def test_due_article_is_published_before_the_setting_changes(client, session, record_property, before):
    record_property("wi", "add-saved-search-alerts#1.5")
    people = _people(client, "writer", "ali")
    word = _word()
    search_id = _search(client, people["ali"], word)["id"]
    assert _set(client, people["ali"], search_id, before).status_code == 200
    _make_due(session, _article(client, people["writer"], word, publishAt=FUTURE))

    # Ayar isteğinden önce başka bir istek makaleyi yayımlamaz.
    assert _set(client, people["ali"], search_id, not before).status_code == 200

    assert _types(client, people["ali"]) == (["search"] if before else [])


def test_due_article_is_published_before_the_search_is_deleted(client, session, record_property):
    record_property("wi", "add-saved-search-alerts#1.5")
    people = _people(client, "writer", "ali")
    word = _word()
    search_id = _watch(client, people["ali"], word)
    _make_due(session, _article(client, people["writer"], word, publishAt=FUTURE))

    assert client.delete(f"{URL}/{search_id}", headers=people["ali"]).status_code == 204

    assert _types(client, people["ali"]) == ["search"]


def test_closing_and_deleting_keep_old_notifications_and_stop_new_ones(client, record_property):
    record_property("wi", "add-saved-search-alerts#1.5")
    people = _people(client, "writer", "ali")
    first, second = _word(), _word()
    closed = _watch(client, people["ali"], first)
    deleted = _watch(client, people["ali"], second)
    _article(client, people["writer"], first)

    assert _set(client, people["ali"], closed, False).status_code == 200
    assert client.delete(f"{URL}/{deleted}", headers=people["ali"]).status_code == 204
    _article(client, people["writer"], f"{first} {second}")

    assert _types(client, people["ali"]) == ["search"]


# 1.6: susturulan etiket


def test_article_with_muted_tag_is_still_notified(client, record_property):
    record_property("wi", "add-saved-search-alerts#1.6")
    people = _people(client, "writer", "ali")
    word, tag = _word(), _word()
    _watch(client, people["ali"], word)
    assert client.post(f"/api/tags/{tag}/mute", headers=people["ali"]).status_code == 200

    _article(client, people["writer"], word, tagList=[tag])

    assert _types(client, people["ali"]) == ["search"]
