"""Haftalık okuma hedefi: `GET`, `PUT`, `DELETE /api/user/reading-goal` ve dışa aktarmadaki `weeklyReadingGoal`."""
import secrets
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from conduit.core.clock import get_now
from conduit.main import app
from conduit.models.article import Article
from conduit.models.reading_history import ReadingHistory
from conduit.models.user import User

PATH = "/api/user/reading-goal"
PASSWORD = "jakejake"
INVALID = {"errors": {"goal": ["is invalid"]}}
BLANK = {"errors": {"goal": ["can't be blank"]}}
# 18 Mart 2026 Çarşamba; içinde bulunulan hafta 16-22 Mart'tır.
NOW = datetime(2026, 3, 18, 12, 0, tzinfo=UTC)


def _register(client, username=None):
    """Kullanıcıyı kaydeder; adını ve `Authorization` header'ını döner."""
    username = username or f"goal-{secrets.token_hex(6)}"
    user = {"username": username, "email": f"{username}@jake.jake", "password": PASSWORD}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return username, {"Authorization": f"Token {response.json()['user']['token']}"}


def _create(client, headers):
    article = {"title": f"goal {secrets.token_hex(6)}", "description": "d", "body": "b"}
    response = client.post("/api/articles", headers=headers, json={"article": article})
    assert response.status_code == 201
    return response.json()["article"]["slug"]


def _read(client, headers, slug):
    assert client.post(f"/api/articles/{slug}/reads", headers=headers).status_code == 204


def _get(client, headers):
    response = client.get(PATH, headers=headers)
    assert response.status_code == 200
    return response.json()


def _put(client, headers, goal):
    response = client.put(PATH, headers=headers, json={"goal": goal})
    assert response.status_code == 200
    return response.json()


def _put_read(session, username, slug, read_at):
    """`username`in geçmişine `read_at` zamanlı kayıt yazar."""
    user_id = session.scalars(select(User.id).where(User.username == username)).one()
    article_id = session.scalars(select(Article.id).where(Article.slug == slug)).one()
    session.add(ReadingHistory(user_id=user_id, article_id=article_id, read_at=read_at))
    session.commit()


@pytest.fixture
def set_now(client):
    """Verilen anı "şimdi" yapar; `client` fixture'ı override'ı test sonunda temizler."""

    def apply(moment):
        app.dependency_overrides[get_now] = lambda: moment

    return apply


# 1.2: saklama, cevap biçimi ve doğrulama


def test_new_user_has_no_goal(client, record_property):
    record_property("wi", "add-weekly-reading-goal#1.2")
    _, reader = _register(client)

    assert _get(client, reader) == {"goal": None, "articlesCount": 0, "enabled": True}


def test_put_stores_goal_and_reports_progress(client, record_property):
    record_property("wi", "add-weekly-reading-goal#1.2")
    _, writer = _register(client)
    _, reader = _register(client)
    _read(client, reader, _create(client, writer))
    expected = {"goal": 3, "articlesCount": 1, "enabled": True}

    assert _put(client, reader, 3) == expected
    assert _get(client, reader) == expected


def test_new_goal_replaces_old_one(client, record_property):
    record_property("wi", "add-weekly-reading-goal#1.2")
    _, reader = _register(client)
    _put(client, reader, 3)

    _put(client, reader, 5)

    assert _get(client, reader)["goal"] == 5


def test_delete_removes_goal_and_is_repeatable(client, record_property):
    record_property("wi", "add-weekly-reading-goal#1.2")
    _, reader = _register(client)
    _put(client, reader, 3)

    first = client.delete(PATH, headers=reader)
    second = client.delete(PATH, headers=reader)

    assert (first.status_code, second.status_code) == (204, 204)
    assert _get(client, reader)["goal"] is None


def test_count_follows_history_and_its_setting(client, record_property):
    record_property("wi", "add-weekly-reading-goal#1.2")
    _, writer = _register(client)
    _, reader = _register(client)
    first, second, third = (_create(client, writer) for _ in range(3))
    for slug in (first, first, second):
        _read(client, reader, slug)
    assert _get(client, reader)["articlesCount"] == 2

    assert client.delete(f"/api/user/history/{second}", headers=reader).status_code == 204
    assert _get(client, reader)["articlesCount"] == 1

    assert client.put("/api/user/history", headers=reader, json={"enabled": False}).status_code == 200
    _read(client, reader, third)
    assert _put(client, reader, 2) == {"goal": 2, "articlesCount": 1, "enabled": False}


def test_deleted_article_is_not_counted(client, record_property):
    record_property("wi", "add-weekly-reading-goal#1.2")
    _, writer = _register(client)
    _, reader = _register(client)
    deleted, kept = _create(client, writer), _create(client, writer)
    _read(client, reader, deleted)
    _read(client, reader, kept)
    assert client.delete(f"/api/articles/{deleted}", headers=writer).status_code == 204

    assert _get(client, reader)["articlesCount"] == 1


@pytest.mark.parametrize(
    "goal",
    [0, 101, -1, 10**20, 2.5, 5.0, "5", "", True, False, [5], {"value": 5}],
    ids=["zero", "101", "negative", "huge", "2.5", "5.0", "string", "empty", "true", "false", "list", "object"],
)
def test_invalid_goal_is_rejected_and_stored_goal_stays(client, record_property, goal):
    record_property("wi", "add-weekly-reading-goal#1.2")
    _, reader = _register(client)
    _put(client, reader, 4)

    response = client.put(PATH, headers=reader, json={"goal": goal})

    assert response.status_code == 422
    assert response.json() == INVALID
    assert _get(client, reader)["goal"] == 4


@pytest.mark.parametrize("body", [{}, {"goal": None}], ids=["missing", "null"])
def test_blank_goal_is_rejected_and_stored_goal_stays(client, record_property, body):
    record_property("wi", "add-weekly-reading-goal#1.2")
    _, reader = _register(client)
    _put(client, reader, 4)

    response = client.put(PATH, headers=reader, json=body)

    assert response.status_code == 422
    assert response.json() == BLANK
    assert _get(client, reader)["goal"] == 4


@pytest.mark.parametrize("method", ["GET", "PUT", "DELETE"])
@pytest.mark.parametrize(
    ("headers", "message"),
    [({}, "is missing"), ({"Authorization": "Token not-a-jwt"}, "is invalid")],
    ids=["no-token", "bad-token"],
)
def test_goal_requires_valid_token(client, record_property, method, headers, message):
    record_property("wi", "add-weekly-reading-goal#1.2")
    # Geçersiz gövde: kimlik kontrolü alan doğrulamasından önce yapılır.
    body = {"goal": 0} if method == "PUT" else None

    response = client.request(method, PATH, headers=headers, json=body)

    assert response.status_code == 401
    assert response.json() == {"errors": {"token": [message]}}


def test_goal_belongs_only_to_its_owner(client, record_property):
    record_property("wi", "add-weekly-reading-goal#1.2")
    owner_name, owner = _register(client)
    _, other = _register(client)
    _put(client, owner, 7)

    assert _get(client, other)["goal"] is None
    _put(client, other, 2)
    assert client.delete(PATH, headers=other).status_code == 204
    assert _get(client, owner)["goal"] == 7
    profile = client.get(f"/api/profiles/{owner_name}", headers=other).json()["profile"]
    assert not {"goal", "weeklyReadingGoal"} & set(profile)


# 1.4: dışa aktarma


def test_export_contains_own_goal_or_null(client, record_property):
    record_property("wi", "add-weekly-reading-goal#1.4")
    _, with_goal = _register(client)
    _, without_goal = _register(client)
    _put(client, with_goal, 5)

    first = client.get("/api/user/export", headers=with_goal)
    second = client.get("/api/user/export", headers=without_goal)

    assert (first.status_code, second.status_code) == (200, 200)
    assert first.json()["weeklyReadingGoal"] == 5
    assert second.json()["weeklyReadingGoal"] is None


def test_export_has_null_after_goal_is_removed(client, record_property):
    record_property("wi", "add-weekly-reading-goal#1.4")
    _, reader = _register(client)
    _put(client, reader, 5)
    assert client.delete(PATH, headers=reader).status_code == 204

    body = client.get("/api/user/export", headers=reader).json()

    assert body["weeklyReadingGoal"] is None


# 1.5: hafta sınırı, sınır değerleri ve hedefi olan hesabın silinmesi


def test_count_starts_at_monday_midnight_in_turkey_and_goal_stays(client, session, set_now, record_property):
    record_property("wi", "add-weekly-reading-goal#1.5")
    set_now(NOW)
    _, writer = _register(client)
    name, reader = _register(client)
    # Pazar 23:59:59 ve Pazartesi 00:00 Türkiye saati (UTC+3).
    _put_read(session, name, _create(client, writer), datetime(2026, 3, 15, 20, 59, 59, tzinfo=UTC))
    _put_read(session, name, _create(client, writer), datetime(2026, 3, 15, 21, 0, tzinfo=UTC))

    assert _put(client, reader, 3) == {"goal": 3, "articlesCount": 1, "enabled": True}

    set_now(NOW + timedelta(weeks=1))

    assert _get(client, reader) == {"goal": 3, "articlesCount": 0, "enabled": True}


@pytest.mark.parametrize("goal", [1, 100])
def test_limit_values_are_accepted(client, record_property, goal):
    record_property("wi", "add-weekly-reading-goal#1.5")
    _, reader = _register(client)

    assert _put(client, reader, goal)["goal"] == goal
    assert _get(client, reader)["goal"] == goal


def test_account_with_goal_can_be_deleted(client, record_property):
    record_property("wi", "add-weekly-reading-goal#1.5")
    name, reader = _register(client)
    _put(client, reader, 5)

    deleted = client.request("DELETE", "/api/user", headers=reader, json={"user": {"password": PASSWORD}})

    assert deleted.status_code == 204
    assert client.get(PATH, headers=reader).status_code == 401
    _, again = _register(client, name)
    assert _get(client, again)["goal"] is None
