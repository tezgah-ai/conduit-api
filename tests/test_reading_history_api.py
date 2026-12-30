"""Okuma geçmişi: `/api/user/history` ve geçmişe yazan `POST /api/articles/{slug}/reads`.

Testler gerçekten commit edilen veriyle çalışır: her request kendi transaction'ında olur ve okunma
zamanları, zaman nasıl üretilirse üretilsin, birbirinden farklıdır.
"""
import secrets
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from conduit.core.database import get_engine
from conduit.main import app

PATH = "/api/user/history"
PASSWORD = "jakejake"
BLANK = {"errors": {"enabled": ["can't be blank"]}}
INVALID = {"errors": {"enabled": ["is invalid"]}}


class Site:
    """Commit edilen veriyle çalışan istemci; kaydettiği kullanıcıları hatırlar."""

    def __init__(self):
        self.client = TestClient(app)
        self.suffix = secrets.token_hex(6)
        self.usernames = []

    def register(self, name):
        username = f"{name}-{self.suffix}"
        self.usernames.append(username)
        user = {"username": username, "email": f"{username}@jake.jake", "password": PASSWORD}
        response = self.client.post("/api/users", json={"user": user})
        assert response.status_code == 201
        return {"Authorization": f"Token {response.json()['user']['token']}"}

    def create(self, headers, name):
        """Başlığının son kelimesi `name` olan yayımlanmış makale; `slug` döner."""
        article = {"title": f"{self.suffix} {name}", "description": "d", "body": "b"}
        response = self.client.post("/api/articles", headers=headers, json={"article": article})
        assert response.status_code == 201
        return response.json()["article"]["slug"]

    def read(self, slug, headers, **kwargs):
        response = self.client.post(f"/api/articles/{slug}/reads", headers=headers, **kwargs)
        assert response.status_code == 204
        assert response.content == b""

    def history(self, headers, query=""):
        response = self.client.get(f"{PATH}{query}", headers=headers)
        assert response.status_code == 200
        return response.json()

    def names(self, headers, query=""):
        """Geçmişteki makalelerin adları ve `historyCount`."""
        body = self.history(headers, query)
        return [item["article"]["title"].split()[-1] for item in body["history"]], body["historyCount"]

    def keep(self, headers, enabled):
        response = self.client.put(PATH, headers=headers, json={"enabled": enabled})
        assert response.status_code == 200
        assert response.json() == {"enabled": enabled}

    def forget(self, headers, slug=None):
        path = PATH if slug is None else f"{PATH}/{slug}"
        response = self.client.delete(path, headers=headers)
        assert response.status_code == 204
        assert response.content == b""

    def remove_committed(self):
        from conduit.models.article import Article
        from conduit.models.user import User

        with get_engine().begin() as conn:
            ids = list(conn.scalars(select(User.id).where(User.username.in_(self.usernames))))
            conn.execute(delete(Article).where(Article.author_id.in_(ids)))
            conn.execute(delete(User).where(User.id.in_(ids)))


@pytest.fixture
def site():
    committed = Site()
    try:
        yield committed
    finally:
        committed.remove_committed()


@pytest.fixture
def scene(site):
    """Bir yazar, bir okuyucu ve yazarın `A`, `B`, `C` makaleleri."""
    writer, reader = site.register("writer"), site.register("reader")
    slugs = {name: site.create(writer, name) for name in ("A", "B", "C")}
    return {"writer": writer, "reader": reader, **slugs}


def _read_in_order(site, scene, *names, who="reader"):
    for name in names:
        site.read(scene[name], scene[who])


# 1.2: okumanın geçmişe yazılması


def test_new_user_has_empty_enabled_history(site, record_property):
    record_property("wi", "add-reading-history#1.3")

    assert site.history(site.register("reader")) == {"history": [], "historyCount": 0, "enabled": True}


def test_read_is_listed_with_article_author_and_time(site, scene, record_property):
    record_property("wi", "add-reading-history#1.2")
    before = datetime.now(UTC)

    _read_in_order(site, scene, "A")

    [item] = site.history(scene["reader"])["history"]
    assert item["article"]["slug"] == scene["A"]
    assert item["article"]["title"] == f"{site.suffix} A"
    assert item["article"]["author"]["username"] == f"writer-{site.suffix}"
    read_at = datetime.fromisoformat(item["readAt"])
    assert read_at.tzinfo is not None
    assert abs((read_at - before).total_seconds()) < 60


def test_reading_again_moves_the_article_to_the_top_with_a_new_time(site, scene, record_property):
    record_property("wi", "add-reading-history#1.2")
    _read_in_order(site, scene, "A", "B")
    first = site.history(scene["reader"])["history"][1]["readAt"]

    _read_in_order(site, scene, "A")

    assert site.names(scene["reader"]) == (["A", "B"], 2)
    again = site.history(scene["reader"])["history"][0]["readAt"]
    assert datetime.fromisoformat(again) > datetime.fromisoformat(first)


def test_own_article_is_not_written_to_history(site, scene, record_property):
    record_property("wi", "add-reading-history#1.2")

    _read_in_order(site, scene, "A", who="writer")

    assert site.names(scene["writer"]) == ([], 0)


def test_anonymous_read_is_not_written_to_any_history(site, scene, record_property):
    record_property("wi", "add-reading-history#1.2")

    site.read(scene["A"], {}, json={"readerId": "browser-1"})

    assert site.names(scene["reader"]) == ([], 0)


def test_disabled_history_is_not_written_but_read_is_counted(site, scene, record_property):
    record_property("wi", "add-reading-history#1.2")
    _read_in_order(site, scene, "A")
    before = site.history(scene["reader"])["history"]
    site.keep(scene["reader"], False)

    _read_in_order(site, scene, "B", "A")

    assert site.history(scene["reader"]) == {"history": before, "historyCount": 1, "enabled": False}
    count = site.client.get(f"/api/articles/{scene['B']}/reads", headers=scene["writer"])
    assert count.json() == {"readCount": 1}


def test_enabling_again_writes_only_later_reads(site, scene, record_property):
    record_property("wi", "add-reading-history#1.2")
    site.keep(scene["reader"], False)
    _read_in_order(site, scene, "A")

    site.keep(scene["reader"], True)
    _read_in_order(site, scene, "B")

    assert site.names(scene["reader"]) == (["B"], 1)
    assert site.history(scene["reader"])["enabled"] is True


# 1.3: liste, sayfalama, silinen yazılar ve ayar


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("", ["C", "B", "A"]),
        ("?limit=1&offset=1", ["B"]),
        ("?limit=2", ["C", "B"]),
        ("?offset=2", ["A"]),
        ("?offset=3", []),
        ("?limit=0", []),
    ],
)
def test_history_is_paginated_newest_first(site, scene, record_property, query, expected):
    record_property("wi", "add-reading-history#1.3")
    _read_in_order(site, scene, "A", "B", "C")

    assert site.names(scene["reader"], query) == (expected, 3)


def test_default_page_has_twenty_entries(site, record_property):
    record_property("wi", "add-reading-history#1.3")
    writer, reader = site.register("writer"), site.register("reader")
    for number in range(21):
        site.read(site.create(writer, f"n{number}"), reader)

    assert site.names(reader) == ([f"n{number}" for number in range(20, 0, -1)], 21)


@pytest.mark.parametrize(
    ("query", "errors"),
    [
        ("?limit=-1&offset=abc", {"limit": ["is invalid"], "offset": ["is invalid"]}),
        ("?limit=abc", {"limit": ["is invalid"]}),
        ("?offset=-1", {"offset": ["is invalid"]}),
    ],
)
def test_invalid_pagination_is_rejected(site, record_property, query, errors):
    record_property("wi", "add-reading-history#1.3")

    response = site.client.get(f"{PATH}{query}", headers=site.register("reader"))

    assert response.status_code == 422
    assert response.json() == {"errors": errors}


def test_deleted_article_is_hidden_until_restored(site, scene, record_property):
    record_property("wi", "add-reading-history#1.3")
    _read_in_order(site, scene, "A", "B")
    before = site.history(scene["reader"])["history"]
    assert site.client.delete(f"/api/articles/{scene['A']}", headers=scene["writer"]).status_code == 204

    assert site.names(scene["reader"]) == (["B"], 1)

    restored = site.client.post(f"/api/user/deleted-articles/{scene['A']}/restore", headers=scene["writer"])
    assert restored.status_code == 200
    assert site.history(scene["reader"])["history"] == before


def test_history_is_visible_only_to_its_owner(site, scene, record_property):
    record_property("wi", "add-reading-history#1.3")
    _read_in_order(site, scene, "A")

    assert site.names(scene["writer"]) == ([], 0)
    assert site.names(site.register("third")) == ([], 0)
    assert site.names(scene["reader"]) == (["A"], 1)


@pytest.mark.parametrize(
    ("body", "expected"),
    [({}, BLANK), ({"enabled": "false"}, INVALID), ({"enabled": 0}, INVALID)],
    ids=["missing", "string", "number"],
)
def test_invalid_setting_is_rejected_and_not_saved(site, record_property, body, expected):
    record_property("wi", "add-reading-history#1.3")
    reader = site.register("reader")

    response = site.client.put(PATH, headers=reader, json=body)

    assert response.status_code == 422
    assert response.json() == expected
    assert site.history(reader)["enabled"] is True


def test_setting_of_one_user_does_not_change_another(site, record_property):
    record_property("wi", "add-reading-history#1.3")
    first, second = site.register("first"), site.register("second")

    site.keep(first, False)

    assert site.history(first)["enabled"] is False
    assert site.history(second)["enabled"] is True


@pytest.mark.parametrize(
    ("method", "path", "task"),
    [
        ("GET", PATH, "1.3"),
        ("PUT", PATH, "1.3"),
        ("DELETE", PATH, "1.4"),
        ("DELETE", f"{PATH}/x", "1.4"),
    ],
)
@pytest.mark.parametrize(
    ("headers", "message"),
    [({}, "is missing"), ({"Authorization": "Token not-a-jwt"}, "is invalid")],
    ids=["no-token", "bad-token"],
)
def test_history_requires_valid_token(client, record_property, method, path, task, headers, message):
    record_property("wi", f"add-reading-history#{task}")

    response = client.request(method, path, headers=headers)

    assert response.status_code == 401
    assert response.json() == {"errors": {"token": [message]}}


# 1.4: silme


def test_deleting_one_entry_twice_keeps_the_others(site, scene, record_property):
    record_property("wi", "add-reading-history#1.4")
    other = site.register("other")
    _read_in_order(site, scene, "A", "B")
    site.read(scene["A"], other)
    site.read(scene["B"], other)

    site.forget(scene["reader"], scene["A"])
    site.forget(scene["reader"], scene["A"])

    assert site.names(scene["reader"]) == (["B"], 1)
    assert site.names(other) == (["B", "A"], 2)


@pytest.mark.parametrize("slug", ["no-such-article", "%00"], ids=["missing", "nul"])
def test_deleting_unknown_slug_succeeds_and_changes_nothing(site, scene, record_property, slug):
    record_property("wi", "add-reading-history#1.4")
    _read_in_order(site, scene, "A")

    site.forget(scene["reader"], slug)

    assert site.names(scene["reader"]) == (["A"], 1)


def test_entry_is_deleted_by_the_old_slug(site, scene, record_property):
    record_property("wi", "add-reading-history#1.4")
    _read_in_order(site, scene, "A", "B")
    changed = {"article": {"title": f"{site.suffix} yeni"}}
    response = site.client.put(f"/api/articles/{scene['A']}", headers=scene["writer"], json=changed)
    assert response.status_code == 200
    assert response.json()["article"]["slug"] != scene["A"]

    site.forget(scene["reader"], scene["A"])

    assert site.names(scene["reader"]) == (["B"], 1)


def test_deleting_all_includes_deleted_articles_and_keeps_others(site, scene, record_property):
    record_property("wi", "add-reading-history#1.4")
    other = site.register("other")
    _read_in_order(site, scene, "A", "B")
    site.read(scene["A"], other)
    assert site.client.delete(f"/api/articles/{scene['A']}", headers=scene["writer"]).status_code == 204

    site.forget(scene["reader"])

    restored = site.client.post(f"/api/user/deleted-articles/{scene['A']}/restore", headers=scene["writer"])
    assert restored.status_code == 200
    assert site.names(scene["reader"]) == ([], 0)
    assert site.names(other) == (["A"], 1)


def test_deleting_history_does_not_lower_the_read_count(site, scene, record_property):
    record_property("wi", "add-reading-history#1.4")
    _read_in_order(site, scene, "A")
    assert site.names(scene["reader"]) == (["A"], 1)

    site.forget(scene["reader"], scene["A"])
    site.forget(scene["reader"])

    count = site.client.get(f"/api/articles/{scene['A']}/reads", headers=scene["writer"])
    assert count.json() == {"readCount": 1}


# 1.1: geçmişi olan yazı ve hesap silinebilir


def test_purging_a_read_article_removes_its_entries(site, scene, record_property):
    record_property("wi", "add-reading-history#1.1")
    _read_in_order(site, scene, "A", "B")
    assert site.client.delete(f"/api/articles/{scene['A']}", headers=scene["writer"]).status_code == 204

    response = site.client.delete(f"/api/user/deleted-articles/{scene['A']}", headers=scene["writer"])

    assert response.status_code == 204
    assert site.names(scene["reader"]) == (["B"], 1)


@pytest.mark.parametrize("who", ["reader", "writer"])
def test_account_with_history_can_be_deleted(site, scene, record_property, who):
    record_property("wi", "add-reading-history#1.1")
    _read_in_order(site, scene, "A")
    assert site.names(scene["reader"]) == (["A"], 1)

    response = site.client.request("DELETE", "/api/user", headers=scene[who], json={"user": {"password": PASSWORD}})

    assert response.status_code == 204
    if who == "writer":
        assert site.names(scene["reader"]) == ([], 0)
