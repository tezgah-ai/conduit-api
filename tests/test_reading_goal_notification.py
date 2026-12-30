"""Haftalık okuma hedefine ulaşınca oluşan `goal` bildirimi ve tercihi.

"Şimdi" `get_now` dependency'sidir: `POST /api/articles/<slug>/reads` hem okuma zamanını hem de haftayı ondan alır.
"""
import secrets
from datetime import UTC, datetime, timedelta

import pytest

from conduit.core.clock import get_now
from conduit.main import app

CHANGE = "add-reading-goal-notification"
GOAL_PATH = "/api/user/reading-goal"
PASSWORD = "jakejake"
# 18 Mart 2026 Çarşamba; içinde bulunulan hafta 16-22 Mart'tır.
NOW = datetime(2026, 3, 18, 12, 0, tzinfo=UTC)
# Türkiye saatiyle (UTC+3) 16 Mart Pazartesi 00:00 ve ondan bir saniye öncesi; UTC'de ikisi de Pazar'dır.
MONDAY = datetime(2026, 3, 15, 21, 0, tzinfo=UTC)
SUNDAY = MONDAY - timedelta(seconds=1)


def _register(client):
    """Kullanıcıyı kaydeder; adını ve `Authorization` header'ını döner."""
    username = f"goal-{secrets.token_hex(6)}"
    user = {"username": username, "email": f"{username}@jake.jake", "password": PASSWORD}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return username, {"Authorization": f"Token {response.json()['user']['token']}"}


def _create(client, headers):
    article = {"title": f"goal {secrets.token_hex(6)}", "description": "d", "body": "b"}
    response = client.post("/api/articles", headers=headers, json={"article": article})
    assert response.status_code == 201
    return response.json()["article"]["slug"]


def _setup(client, goal=None, articles=2):
    """Bir okuyucu (adı ve header'ı) ve başka bir yazarın `articles` yazısı."""
    _, writer = _register(client)
    name, reader = _register(client)
    if goal is not None:
        _set_goal(client, reader, goal)
    return name, reader, [_create(client, writer) for _ in range(articles)]


def _set_goal(client, headers, goal):
    assert client.put(GOAL_PATH, headers=headers, json={"goal": goal}).status_code == 200


def _read(client, headers, slug):
    assert client.post(f"/api/articles/{slug}/reads", headers=headers).status_code == 204


def _turn(client, headers, enabled):
    body = {"user": {"notificationPreferences": {"goal": enabled}}}
    response = client.put("/api/user", headers=headers, json=body)
    assert response.status_code == 200, response.text
    return response.json()["user"]["notificationPreferences"]


def _notifications(client, headers):
    response = client.get("/api/notifications", headers=headers)
    assert response.status_code == 200
    return response.json()


def _count(client, headers):
    return _notifications(client, headers)["notificationsCount"]


@pytest.fixture
def set_now(client):
    """Verilen anı "şimdi" yapar; `client` fixture'ı override'ı test sonunda temizler."""

    def apply(moment):
        app.dependency_overrides[get_now] = lambda: moment

    return apply


# 1.2: tercih


def test_goal_preference_is_on_by_default_and_changes_alone(client, record_property):
    record_property("wi", f"{CHANGE}#1.2")
    _, reader = _register(client)
    before = client.get("/api/user", headers=reader).json()["user"]["notificationPreferences"]
    assert before.get("goal") is True

    changed = _turn(client, reader, False)

    assert changed == {**before, "goal": False}
    exported = client.get("/api/user/export", headers=reader)
    assert exported.status_code == 200
    assert exported.json()["notificationPreferences"] == changed
    assert _turn(client, reader, True) == before


@pytest.mark.parametrize("value", [None, "false", 0], ids=["null", "text", "number"])
def test_goal_preference_must_be_boolean(client, record_property, value):
    record_property("wi", f"{CHANGE}#1.2")
    _, reader = _register(client)
    body = {"user": {"notificationPreferences": {"goal": value}}}

    response = client.put("/api/user", headers=reader, json=body)

    assert response.status_code == 422
    assert response.json() == {"errors": {"notificationPreferences": ["is invalid"]}}


# 1.3: bildirimin oluşması


def test_read_that_reaches_goal_notifies_reader_only(client, record_property):
    record_property("wi", f"{CHANGE}#1.3")
    _, writer = _register(client)
    name, reader = _register(client)
    first, second = _create(client, writer), _create(client, writer)
    _set_goal(client, reader, 2)

    _read(client, reader, first)
    assert _count(client, reader) == 0
    _read(client, reader, second)

    body = _notifications(client, reader)
    assert (body["notificationsCount"], body["unreadCount"]) == (1, 1)
    item = body["notifications"][0]
    assert (item["type"], item["actor"]["username"], item["article"]) == ("goal", name, None)
    assert _count(client, writer) == 0


def test_reading_past_the_goal_does_not_notify_again(client, record_property):
    record_property("wi", f"{CHANGE}#1.3")
    _, reader, slugs = _setup(client, goal=1, articles=3)

    for slug in slugs:
        _read(client, reader, slug)

    assert _count(client, reader) == 1


def test_rereading_same_article_does_not_reach_goal(client, record_property):
    record_property("wi", f"{CHANGE}#1.3")
    _, reader, (slug,) = _setup(client, goal=2, articles=1)

    _read(client, reader, slug)
    _read(client, reader, slug)

    assert _count(client, reader) == 0


@pytest.mark.parametrize(("old", "new"), [(None, 2), (5, 2), (5, 1)], ids=["set", "lowered", "lowered-below"])
def test_goal_reached_by_setting_or_lowering_is_not_notified(client, record_property, old, new):
    record_property("wi", f"{CHANGE}#1.3")
    _, reader, (first, second, third) = _setup(client, goal=old, articles=3)
    _read(client, reader, first)
    _read(client, reader, second)

    _set_goal(client, reader, new)
    assert _count(client, reader) == 0
    _read(client, reader, second)
    _read(client, reader, third)

    assert _count(client, reader) == 0


@pytest.mark.parametrize("goal", [None, 1], ids=["no-goal", "history-off"])
def test_no_notification_without_goal_or_history(client, record_property, goal):
    record_property("wi", f"{CHANGE}#1.3")
    _, reader, (slug,) = _setup(client, goal=goal, articles=1)
    if goal is not None:
        assert client.put("/api/user/history", headers=reader, json={"enabled": False}).status_code == 200

    _read(client, reader, slug)

    assert _count(client, reader) == 0
    # Tür listesinde `goal` vardır: boş liste özelliğin yokluğundan değildir.
    preferences = client.get("/api/user", headers=reader).json()["user"]["notificationPreferences"]
    assert preferences.get("goal") is True


def test_own_article_does_not_reach_goal_but_others_does(client, record_property):
    record_property("wi", f"{CHANGE}#1.3")
    _, reader, (other,) = _setup(client, goal=1, articles=1)

    _read(client, reader, _create(client, reader))
    assert _count(client, reader) == 0
    _read(client, reader, other)

    assert _count(client, reader) == 1


def test_disabled_type_creates_no_notification(client, record_property):
    record_property("wi", f"{CHANGE}#1.3")
    _, reader, (slug,) = _setup(client, goal=1, articles=1)
    _turn(client, reader, False)

    _read(client, reader, slug)

    assert _count(client, reader) == 0


@pytest.mark.parametrize("change", ["raised", "removed"])
def test_notification_stays_after_goal_changes(client, record_property, change):
    record_property("wi", f"{CHANGE}#1.3")
    _, reader, (slug,) = _setup(client, goal=1, articles=1)
    _read(client, reader, slug)

    if change == "raised":
        _set_goal(client, reader, 5)
    else:
        assert client.delete(GOAL_PATH, headers=reader).status_code == 204

    assert [item["type"] for item in _notifications(client, reader)["notifications"]] == ["goal"]


# 1.5: hafta sınırı


def test_new_week_notifies_again_when_goal_is_reached(client, set_now, record_property):
    record_property("wi", f"{CHANGE}#1.5")
    set_now(NOW)
    _, reader, (first, second) = _setup(client, goal=2)
    _read(client, reader, first)
    _read(client, reader, second)
    assert _count(client, reader) == 1

    set_now(NOW + timedelta(weeks=1))
    _read(client, reader, first)
    assert _count(client, reader) == 1
    _read(client, reader, second)

    body = _notifications(client, reader)
    assert [item["type"] for item in body["notifications"]] == ["goal", "goal"]


def test_week_turns_on_monday_midnight_in_turkey(client, set_now, record_property):
    record_property("wi", f"{CHANGE}#1.5")
    set_now(SUNDAY)
    _, reader, (first, second) = _setup(client, goal=1)
    _read(client, reader, first)
    assert _count(client, reader) == 1

    set_now(MONDAY)
    _read(client, reader, second)

    assert _count(client, reader) == 2


def test_whole_week_from_monday_to_sunday_notifies_once(client, set_now, record_property):
    record_property("wi", f"{CHANGE}#1.5")
    set_now(MONDAY)
    _, reader, (first, second) = _setup(client, goal=1)
    _read(client, reader, first)

    set_now(SUNDAY + timedelta(weeks=1))
    _set_goal(client, reader, 2)
    _read(client, reader, second)

    assert _count(client, reader) == 1


def test_reads_of_previous_week_do_not_count(client, set_now, record_property):
    record_property("wi", f"{CHANGE}#1.5")
    set_now(SUNDAY)
    _, reader, (first, second, third) = _setup(client, goal=2, articles=3)
    _read(client, reader, first)

    set_now(MONDAY)
    _read(client, reader, second)
    assert _count(client, reader) == 0
    _read(client, reader, third)

    assert _count(client, reader) == 1


# 1.6: haftada bir kez, kapalı tür ve dışa aktarma


def test_removing_from_history_and_rereading_does_not_notify_again(client, record_property):
    record_property("wi", f"{CHANGE}#1.6")
    _, reader, (first, second) = _setup(client, goal=2)
    _read(client, reader, first)
    _read(client, reader, second)
    assert _count(client, reader) == 1

    assert client.delete(f"/api/user/history/{second}", headers=reader).status_code == 204
    _read(client, reader, second)

    assert _count(client, reader) == 1


def test_resetting_goal_does_not_notify_again_in_same_week(client, record_property):
    record_property("wi", f"{CHANGE}#1.6")
    _, reader, (first, second) = _setup(client, goal=1)
    _read(client, reader, first)

    assert client.delete(GOAL_PATH, headers=reader).status_code == 204
    _set_goal(client, reader, 2)
    _read(client, reader, second)

    assert _count(client, reader) == 1


def test_goal_reached_while_disabled_is_not_backfilled_but_raised_goal_notifies(client, record_property):
    record_property("wi", f"{CHANGE}#1.6")
    _, reader, (first, second) = _setup(client, goal=1)
    _turn(client, reader, False)
    _read(client, reader, first)

    _turn(client, reader, True)
    _read(client, reader, first)
    assert _count(client, reader) == 0

    _set_goal(client, reader, 2)
    _read(client, reader, second)

    assert [item["type"] for item in _notifications(client, reader)["notifications"]] == ["goal"]


def test_export_has_goal_notification_without_article(client, record_property):
    record_property("wi", f"{CHANGE}#1.6")
    name, reader, (slug,) = _setup(client, goal=1, articles=1)
    _read(client, reader, slug)

    response = client.get("/api/user/export", headers=reader)

    assert response.status_code == 200
    items = response.json()["notifications"]
    assert [(item["type"], item["actor"], item["article"]) for item in items] == [("goal", name, None)]
