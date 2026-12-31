"""Hatırlatmalar: kurma, doğrulama, listeleme, silme, teslim ve silinen yazı.

Zamanın geçmesi beklenmez; testler `ArticleReminder.remind_at` değerini geçmişe alır.
"""
import time
from datetime import UTC, datetime, timedelta, timezone

import pytest
from sqlalchemy import event, func, select, update

from conduit.models.article import Article

CHANGE = "add-article-reminders"
PASSWORD = "jakejake"
INVALID = {"errors": {"remindAt": ["is invalid"]}}
BLANK = {"errors": {"remindAt": ["can't be blank"]}}
NONE = {"reminder": None}


def _register(client, username):
    """Kullanıcıyı kaydeder ve `Authorization` header'ını döner."""
    user = {"username": username, "email": f"{username}@jake.jake", "password": PASSWORD}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _create(client, headers, title, **fields):
    article = {"title": title, "description": "d", "body": "b", **fields}
    response = client.post("/api/articles", headers=headers, json={"article": article})
    assert response.status_code == 201
    return response.json()["article"]["slug"]


def _later(**delta):
    return (datetime.now(UTC) + timedelta(**delta)).replace(microsecond=0)


def _parse(value):
    return datetime.fromisoformat(value)


def _url(slug):
    return f"/api/articles/{slug}/reminder"


def _put(client, headers, slug, remind_at):
    value = remind_at.isoformat() if isinstance(remind_at, datetime) else remind_at
    return client.put(_url(slug), headers=headers, json={"reminder": {"remindAt": value}})


def _set(client, headers, slug, **delta):
    moment = _later(**(delta or {"days": 1}))
    assert _put(client, headers, slug, moment).status_code == 200
    return moment


def _get(client, headers, slug):
    response = client.get(_url(slug), headers=headers)
    assert response.status_code == 200
    return response.json()


def _list(client, headers, query=""):
    response = client.get(f"/api/user/reminders{query}", headers=headers)
    assert response.status_code == 200
    return response.json()


def _titles(body):
    return [item["article"]["title"] for item in body["reminders"]]


def _notifications(client, headers):
    response = client.get("/api/notifications", headers=headers)
    assert response.status_code == 200
    return response.json()


def _stored(connection, slug):
    """`slug` makalesine kayıtlı hatırlatma sayısı."""
    from conduit.models.article_reminder import ArticleReminder

    article_id = select(Article.id).where(Article.slug == slug).scalar_subquery()
    query = select(func.count()).select_from(ArticleReminder).where(ArticleReminder.article_id == article_id)
    return connection.execute(query).scalar_one()


def _expire(connection, slug):
    """`slug` makalesinin hatırlatmalarının zamanını bir dakika öncesine alır ve o anı döner."""
    from conduit.models.article_reminder import ArticleReminder

    moment = _later(minutes=-1)
    article_id = select(Article.id).where(Article.slug == slug).scalar_subquery()
    query = update(ArticleReminder).where(ArticleReminder.article_id == article_id).values(remind_at=moment)
    assert connection.execute(query).rowcount >= 1
    return moment


def _delete_article(client, headers, slug):
    assert client.delete(f"/api/articles/{slug}", headers=headers).status_code == 204


def _restore(client, headers, slug):
    response = client.post(f"/api/user/deleted-articles/{slug}/restore", headers=headers)
    assert response.status_code == 200


def _delete_account(client, headers):
    response = client.request("DELETE", "/api/user", headers=headers, json={"user": {"password": PASSWORD}})
    assert response.status_code == 204


@pytest.fixture
def world(client):
    """Bir yazar, iki okuyucu ve yazarın yayımlanmış bir makalesi."""
    writer = _register(client, "yazar")
    return {
        "writer": writer,
        "ali": _register(client, "ali"),
        "ayse": _register(client, "ayse"),
        "slug": _create(client, writer, "Hatirlanacak"),
    }


# 1.2: kurma, okuma, silme


def test_put_creates_reminder_and_get_returns_it(client, world, record_property):
    record_property("wi", f"{CHANGE}#1.2")
    ali, slug = world["ali"], world["slug"]
    assert _get(client, ali, slug) == NONE
    moment = _later(days=1)

    response = _put(client, ali, slug, moment)

    assert response.status_code == 200
    reminder = response.json()["reminder"]
    assert _parse(reminder["remindAt"]) == moment
    assert reminder["article"] == {"slug": slug, "title": "Hatirlanacak"}
    assert _get(client, ali, slug) == response.json()
    assert _get(client, world["ayse"], slug) == NONE


def test_put_keeps_the_instant_of_an_offset_time(client, world, record_property):
    record_property("wi", f"{CHANGE}#1.2")
    moment = _later(days=2).astimezone(timezone(timedelta(hours=3)))

    response = _put(client, world["ali"], world["slug"], moment)

    assert response.status_code == 200
    assert _parse(response.json()["reminder"]["remindAt"]) == moment


def test_second_put_replaces_the_reminder(client, world, record_property):
    record_property("wi", f"{CHANGE}#1.2")
    ali, slug = world["ali"], world["slug"]
    _set(client, ali, slug)

    second = _set(client, ali, slug, days=7)

    body = _list(client, ali)
    assert body["remindersCount"] == 1
    assert [_parse(item["remindAt"]) for item in body["reminders"]] == [second]


def test_put_accepts_just_under_366_days(client, world, record_property):
    record_property("wi", f"{CHANGE}#1.2")

    response = _put(client, world["ali"], world["slug"], _later(days=366, hours=-1))

    assert response.status_code == 200


@pytest.mark.parametrize(
    "value",
    [
        lambda: _later(minutes=-1).isoformat(),
        lambda: _later(days=366, hours=1).isoformat(),
        lambda: _later(days=400).isoformat(),
        lambda: "yarın",
        lambda: _later(days=10).date().isoformat(),
        lambda: _later(days=1).replace(tzinfo=None).isoformat(),
        lambda: 5,
    ],
    ids=["past", "over-366-days", "400-days", "text", "date-only", "naive", "number"],
)
def test_invalid_remind_at_is_rejected_and_changes_nothing(client, world, record_property, value):
    record_property("wi", f"{CHANGE}#1.2")
    ali, slug = world["ali"], world["slug"]
    first = _set(client, ali, slug)

    response = _put(client, ali, slug, value())

    assert response.status_code == 422
    assert response.json() == INVALID
    assert _parse(_get(client, ali, slug)["reminder"]["remindAt"]) == first


def test_missing_remind_at_is_blank(client, world, record_property):
    record_property("wi", f"{CHANGE}#1.2")

    response = client.put(_url(world["slug"]), headers=world["ali"], json={"reminder": {}})

    assert response.status_code == 422
    assert response.json() == BLANK


@pytest.mark.parametrize("target", ["unknown", "own-draft", "other-draft", "deleted"])
def test_unavailable_article_gives_404(client, world, record_property, target):
    record_property("wi", f"{CHANGE}#1.2")
    ali, writer = world["ali"], world["writer"]
    if target == "unknown":
        slug = "olmayan-yazi"
    elif target == "own-draft":
        slug = _create(client, ali, "Taslagim", draft=True)
    elif target == "other-draft":
        slug = _create(client, writer, "Baskasinin taslagi", draft=True)
    else:
        slug = world["slug"]
        _delete_article(client, writer, slug)

    assert _put(client, ali, slug, _later(days=1)).status_code == 404
    assert client.get(_url(slug), headers=ali).status_code == 404
    assert client.delete(_url(slug), headers=ali).status_code == 404


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Token bozuk"}], ids=["no-token", "bad-token"])
def test_reminder_endpoints_require_token(client, world, record_property, headers):
    record_property("wi", f"{CHANGE}#1.2")
    url = _url(world["slug"])
    body = {"reminder": {"remindAt": _later(days=1).isoformat()}}

    assert client.get(url, headers=headers).status_code == 401
    assert client.put(url, headers=headers, json=body).status_code == 401
    assert client.delete(url, headers=headers).status_code == 401
    assert client.get("/api/user/reminders", headers=headers).status_code == 401


def test_delete_is_idempotent_and_removes_only_own_reminder(client, world, record_property):
    record_property("wi", f"{CHANGE}#1.2")
    ali, ayse, slug = world["ali"], world["ayse"], world["slug"]
    _set(client, ali, slug)
    _set(client, ayse, slug)

    first = client.delete(_url(slug), headers=ali)
    second = client.delete(_url(slug), headers=ali)

    assert (first.status_code, second.status_code) == (204, 204)
    assert _get(client, ali, slug) == NONE
    assert _list(client, ali) == {"reminders": [], "remindersCount": 0}
    assert _list(client, ayse)["remindersCount"] == 1


# 1.3: liste


def test_list_is_nearest_first_own_only_and_paginated(client, world, record_property):
    record_property("wi", f"{CHANGE}#1.3")
    ali, writer = world["ali"], world["writer"]
    far = _create(client, writer, "A")
    near = _create(client, writer, "B")
    far_at = _set(client, ali, far, days=7)
    near_at = _set(client, ali, near, days=1)
    _set(client, world["ayse"], far)

    body = _list(client, ali)

    assert body["remindersCount"] == 2
    assert _titles(body) == ["B", "A"]
    assert [item["article"]["slug"] for item in body["reminders"]] == [near, far]
    assert [_parse(item["remindAt"]) for item in body["reminders"]] == [near_at, far_at]
    second = _list(client, ali, "?limit=1&offset=1")
    assert _titles(second) == ["A"]
    assert second["remindersCount"] == 2


def test_list_returns_20_by_default(client, world, record_property):
    record_property("wi", f"{CHANGE}#1.3")
    ali, writer = world["ali"], world["writer"]
    for number in range(21):
        _set(client, ali, _create(client, writer, f"yazi {number:02}"), days=number + 1)

    body = _list(client, ali)

    assert _titles(body) == [f"yazi {number:02}" for number in range(20)]
    assert body["remindersCount"] == 21
    assert _titles(_list(client, ali, "?offset=20")) == ["yazi 20"]


def test_list_neither_shows_nor_counts_deleted_articles(client, world, record_property):
    record_property("wi", f"{CHANGE}#1.3")
    ali, writer, slug = world["ali"], world["writer"], world["slug"]
    _set(client, ali, slug)
    _set(client, ali, _create(client, writer, "Kalan"), days=2)
    _delete_article(client, writer, slug)

    body = _list(client, ali)

    assert _titles(body) == ["Kalan"]
    assert body["remindersCount"] == 1


# 1.4: teslim


def test_due_reminder_becomes_one_unread_notification(client, connection, world, record_property):
    record_property("wi", f"{CHANGE}#1.4")
    ali, slug = world["ali"], world["slug"]
    _set(client, ali, slug)
    assert _notifications(client, ali)["notificationsCount"] == 0
    moment = _expire(connection, slug)

    first = _notifications(client, ali)
    second = _notifications(client, ali)

    assert (first["notificationsCount"], second["notificationsCount"]) == (1, 1)
    [item] = second["notifications"]
    assert item["type"] == "reminder"
    assert item["actor"]["username"] == "ali"
    assert item["article"] == {"slug": slug, "title": "Hatirlanacak"}
    assert _parse(item["createdAt"]) == moment
    assert item["read"] is False
    assert _list(client, ali)["remindersCount"] == 0
    assert _stored(connection, slug) == 0
    assert _notifications(client, world["ayse"])["notificationsCount"] == 0


@pytest.mark.parametrize("path", ["list", "single"])
def test_due_reminder_is_no_longer_pending_without_another_request(
    client, connection, world, record_property, path
):
    record_property("wi", f"{CHANGE}#1.4")
    ali, slug = world["ali"], world["slug"]
    _set(client, ali, slug)
    _expire(connection, slug)

    if path == "list":
        assert _list(client, ali) == {"reminders": [], "remindersCount": 0}
    else:
        assert _get(client, ali, slug) == NONE

    assert _notifications(client, ali)["notificationsCount"] == 1


def test_mark_all_read_delivers_due_reminder_first(client, connection, world, record_property):
    record_property("wi", f"{CHANGE}#1.4")
    ali, slug = world["ali"], world["slug"]
    _set(client, ali, slug)
    _expire(connection, slug)

    assert client.post("/api/notifications/read", headers=ali).status_code == 200

    assert [(item["type"], item["read"]) for item in _notifications(client, ali)["notifications"]] == [
        ("reminder", True)
    ]


def test_new_reminder_after_delivery_notifies_again(client, connection, world, record_property):
    record_property("wi", f"{CHANGE}#1.4")
    ali, slug = world["ali"], world["slug"]
    for expected in (1, 2):
        _set(client, ali, slug)
        _expire(connection, slug)
        assert _notifications(client, ali)["notificationsCount"] == expected


def test_deleted_or_postponed_reminder_is_not_notified(client, world, record_property):
    record_property("wi", f"{CHANGE}#1.4")
    ali, writer, slug = world["ali"], world["writer"], world["slug"]
    other = _create(client, writer, "Ertelenen")
    _set(client, ali, slug, seconds=3)
    first_time = _set(client, ali, other, seconds=3)
    assert client.delete(_url(slug), headers=ali).status_code == 204
    _set(client, ali, other, days=1)

    # Silinen ve ertelenen kayıtların ilk zamanı gerçekten geçmelidir.
    time.sleep(max(0.0, (first_time - datetime.now(UTC)).total_seconds()) + 0.5)

    assert _notifications(client, ali)["notificationsCount"] == 0
    assert _list(client, ali)["remindersCount"] == 1


def test_failed_notification_insert_keeps_the_reminder(client, connection, world, record_property):
    """Kayıt silme ve bildirim ekleme tek transaction'dır."""
    record_property("wi", f"{CHANGE}#1.4")
    ali, slug = world["ali"], world["slug"]
    _set(client, ali, slug)
    _expire(connection, slug)
    failed = []

    class Failure(Exception):
        pass

    def fail(conn, cursor, statement, parameters, context, executemany):
        if "INSERT INTO NOTIFICATIONS" in statement.upper():
            failed.append(True)
            raise Failure

    event.listen(connection, "before_cursor_execute", fail)
    try:
        try:
            assert client.get("/api/notifications", headers=ali).status_code >= 500
        except Failure:
            pass
    finally:
        event.remove(connection, "before_cursor_execute", fail)

    assert failed
    assert _stored(connection, slug) == 1
    assert _notifications(client, ali)["notificationsCount"] == 1


# 1.5: silinen yazı


@pytest.mark.parametrize("read_while_deleted", [True, False], ids=["read-while-deleted", "unread"])
def test_reminder_due_while_article_deleted_is_never_notified(
    client, connection, world, record_property, read_while_deleted
):
    record_property("wi", f"{CHANGE}#1.5")
    ali, writer, slug = world["ali"], world["writer"], world["slug"]
    _set(client, ali, slug)
    _delete_article(client, writer, slug)
    _expire(connection, slug)
    if read_while_deleted:
        assert _notifications(client, ali)["notificationsCount"] == 0

    _restore(client, writer, slug)

    assert _notifications(client, ali)["notificationsCount"] == 0
    assert _list(client, ali)["remindersCount"] == 0
    assert _get(client, ali, slug) == NONE
    assert _stored(connection, slug) == 0


def test_reminder_restored_before_its_time_stays_pending(client, world, record_property):
    record_property("wi", f"{CHANGE}#1.5")
    ali, writer, slug = world["ali"], world["writer"], world["slug"]
    moment = _set(client, ali, slug)
    _delete_article(client, writer, slug)
    assert _list(client, ali)["remindersCount"] == 0

    _restore(client, writer, slug)

    body = _list(client, ali)
    assert body["remindersCount"] == 1
    assert _parse(body["reminders"][0]["remindAt"]) == moment


def test_reminder_due_before_deletion_is_notified_and_hidden_while_deleted(
    client, connection, world, record_property
):
    record_property("wi", f"{CHANGE}#1.5")
    ali, writer, slug = world["ali"], world["writer"], world["slug"]
    _set(client, ali, slug)
    _expire(connection, slug)

    _delete_article(client, writer, slug)

    assert _notifications(client, ali)["notificationsCount"] == 0
    _restore(client, writer, slug)
    assert [item["type"] for item in _notifications(client, ali)["notifications"]] == ["reminder"]


# 1.1 ve 1.7: kayıtların silinmesi


def test_permanent_article_deletion_removes_reminders(client, connection, world, record_property):
    record_property("wi", f"{CHANGE}#1.7")
    from conduit.models.article_reminder import ArticleReminder

    ali, writer, slug = world["ali"], world["writer"], world["slug"]
    _set(client, ali, slug)
    _delete_article(client, writer, slug)

    assert client.delete(f"/api/user/deleted-articles/{slug}", headers=writer).status_code == 204

    assert connection.execute(select(func.count()).select_from(ArticleReminder)).scalar_one() == 0


@pytest.mark.parametrize("who", ["ali", "writer"])
def test_account_deletion_removes_related_reminders(client, connection, world, record_property, who):
    """Okuyucunun hesabı kendi hatırlatmasını, yazarınki yazılarındaki hatırlatmaları götürür."""
    record_property("wi", f"{CHANGE}#1.1")
    slug = world["slug"]
    _set(client, world["ali"], slug)
    _set(client, world["ayse"], slug)
    from conduit.models.article_reminder import ArticleReminder

    _delete_account(client, world[who])

    remaining = connection.execute(select(func.count()).select_from(ArticleReminder)).scalar_one()
    assert remaining == (1 if who == "ali" else 0)
