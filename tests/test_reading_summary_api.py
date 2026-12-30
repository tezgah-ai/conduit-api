"""Haftalık okuma özeti: `GET /api/user/reading-summary`.

Şimdiki zaman `conduit.core.clock.get_now` dependency'sinden gelir: argümansızdır, timezone'lu `datetime`
döner ve testte `app.dependency_overrides` ile değiştirilir.
"""
import re
import secrets
from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, event, select, update

from conduit.core.database import get_engine
from conduit.main import app
from conduit.models.article import Article
from conduit.models.reading_history import ReadingHistory
from conduit.models.user import User

PATH = "/api/user/reading-summary"
PASSWORD = "jakejake"
# 18 Mart 2026 Çarşamba; içinde bulunulan hafta 16-22 Mart'tır.
NOW = datetime(2026, 3, 18, 12, 0, tzinfo=UTC)
STARTS = [
    "2026-03-16",
    "2026-03-09",
    "2026-03-02",
    "2026-02-23",
    "2026-02-16",
    "2026-02-09",
    "2026-02-02",
    "2026-01-26",
]


class Site:
    """API üzerinden kullanıcı ve makale oluşturan istemci."""

    def __init__(self, client):
        self.client = client
        self.suffix = secrets.token_hex(6)
        self.usernames = []
        self.titles = 0

    def name(self, name):
        return f"{name}-{self.suffix}"

    def register(self, name):
        username = self.name(name)
        self.usernames.append(username)
        user = {"username": username, "email": f"{username}@jake.jake", "password": PASSWORD}
        response = self.client.post("/api/users", json={"user": user})
        assert response.status_code == 201
        return {"Authorization": f"Token {response.json()['user']['token']}"}

    def create(self, headers, *tags):
        self.titles += 1
        article = {"title": f"{self.suffix} {self.titles}", "description": "d", "body": "b", "tagList": list(tags)}
        response = self.client.post("/api/articles", headers=headers, json={"article": article})
        assert response.status_code == 201
        return response.json()["article"]["slug"]

    def read(self, slug, headers):
        response = self.client.post(f"/api/articles/{slug}/reads", headers=headers)
        assert response.status_code == 204

    def summary(self, headers):
        response = self.client.get(PATH, headers=headers)
        assert response.status_code == 200
        return response.json()


def _put_read(session, site, reader, slug, read_at):
    """`reader` adlı kullanıcının geçmişine `read_at` zamanlı kayıt yazar."""
    user_id = session.scalars(select(User.id).where(User.username == site.name(reader))).one()
    article_id = session.scalars(select(Article.id).where(Article.slug == slug)).one()
    session.add(ReadingHistory(user_id=user_id, article_id=article_id, read_at=read_at))
    session.commit()


def _counts(body):
    return [week["articlesCount"] for week in body["weeks"]]


def _tags(*pairs):
    return [{"name": name, "count": count} for name, count in pairs]


@pytest.fixture
def site(client):
    return Site(client)


@pytest.fixture
def set_now(client):
    """Verilen anı "şimdi" yapar; `client` fixture'ı override'ı test sonunda temizler."""

    def apply(moment):
        from conduit.core.clock import get_now

        app.dependency_overrides[get_now] = lambda: moment

    return apply


# 1.1: endpoint, kayıtların kaynağı ve `enabled`


@pytest.mark.parametrize(
    ("headers", "message"),
    [({}, "is missing"), ({"Authorization": "Token not-a-jwt"}, "is invalid")],
    ids=["no-token", "bad-token"],
)
def test_summary_requires_valid_token(client, record_property, headers, message):
    record_property("wi", "add-weekly-reading-summary#1.1")

    response = client.get(PATH, headers=headers)

    assert response.status_code == 401
    assert response.json() == {"errors": {"token": [message]}}


def test_new_user_gets_eight_empty_weeks(site, record_property):
    record_property("wi", "add-weekly-reading-summary#1.1")

    body = site.summary(site.register("reader"))

    assert body["enabled"] is True
    assert len(body["weeks"]) == 8
    for week in body["weeks"]:
        assert week == {"start": week["start"], "end": week["end"], "articlesCount": 0, "tags": [], "authors": []}


def test_summary_counts_only_the_owners_history(site, record_property):
    record_property("wi", "add-weekly-reading-summary#1.1")
    writer, reader = site.register("writer"), site.register("reader")
    site.read(site.create(writer, "x"), reader)

    assert _counts(site.summary(reader)) == [1, 0, 0, 0, 0, 0, 0, 0]
    assert _counts(site.summary(writer)) == [0] * 8


def test_deleted_article_is_not_counted(site, record_property):
    record_property("wi", "add-weekly-reading-summary#1.1")
    writer, other = site.register("writer"), site.register("other")
    reader = site.register("reader")
    deleted, kept = site.create(writer, "gone"), site.create(other, "kept")
    site.read(deleted, reader)
    site.read(kept, reader)
    assert site.client.delete(f"/api/articles/{deleted}", headers=writer).status_code == 204

    week = site.summary(reader)["weeks"][0]

    assert week["articlesCount"] == 1
    assert week["tags"] == _tags(("kept", 1))
    assert week["authors"] == [{"username": site.name("other"), "count": 1}]


def test_article_removed_from_history_is_not_counted(site, record_property):
    record_property("wi", "add-weekly-reading-summary#1.1")
    writer, reader = site.register("writer"), site.register("reader")
    removed, kept = site.create(writer), site.create(writer)
    site.read(removed, reader)
    site.read(kept, reader)
    assert site.client.delete(f"/api/user/history/{removed}", headers=reader).status_code == 204

    assert site.summary(reader)["weeks"][0]["articlesCount"] == 1


def test_disabled_history_keeps_counting_old_entries(site, record_property):
    record_property("wi", "add-weekly-reading-summary#1.1")
    writer, reader = site.register("writer"), site.register("reader")
    site.read(site.create(writer), reader)
    response = site.client.put("/api/user/history", headers=reader, json={"enabled": False})
    assert response.status_code == 200
    site.read(site.create(writer), reader)

    body = site.summary(reader)

    assert body["enabled"] is False
    assert body["weeks"][0]["articlesCount"] == 1


# 1.2: haftalık sayılar ve sıralama


def test_top_three_tags_are_ordered_by_count_then_name(site, record_property):
    record_property("wi", "add-weekly-reading-summary#1.2")
    writer, reader = site.register("writer"), site.register("reader")
    for tags in (["d", "c"], ["d", "b"], ["d", "c", "a"]):
        site.read(site.create(writer, *tags), reader)

    assert site.summary(reader)["weeks"][0]["tags"] == _tags(("d", 3), ("c", 2), ("a", 1))


def test_top_three_authors_are_ordered_by_count_then_name(site, record_property):
    record_property("wi", "add-weekly-reading-summary#1.2")
    reader = site.register("reader")
    # Okuma ve kayıt sırası ad sırasının tersidir.
    for name, count in (("r", 1), ("q", 1), ("p", 1), ("s", 2)):
        writer = site.register(name)
        for _ in range(count):
            site.read(site.create(writer), reader)

    assert site.summary(reader)["weeks"][0]["authors"] == [
        {"username": site.name("s"), "count": 2},
        {"username": site.name("p"), "count": 1},
        {"username": site.name("q"), "count": 1},
    ]


def test_each_week_has_its_own_counts_tags_and_authors(site, session, set_now, record_property):
    record_property("wi", "add-weekly-reading-summary#1.2")
    set_now(NOW)
    first, second = site.register("first"), site.register("second")
    reader = site.register("reader")
    _put_read(session, site, "reader", site.create(first, "new"), NOW)
    for _ in range(2):
        _put_read(session, site, "reader", site.create(second, "old"), NOW - timedelta(weeks=1))

    weeks = site.summary(reader)["weeks"]

    assert weeks[0] == {
        "start": "2026-03-16",
        "end": "2026-03-22",
        "articlesCount": 1,
        "tags": _tags(("new", 1)),
        "authors": [{"username": site.name("first"), "count": 1}],
    }
    assert weeks[1] == {
        "start": "2026-03-09",
        "end": "2026-03-15",
        "articlesCount": 2,
        "tags": _tags(("old", 2)),
        "authors": [{"username": site.name("second"), "count": 2}],
    }


# 1.3: verilen "şimdi" ile hafta sınırları


def test_weeks_run_from_monday_to_sunday_newest_first(site, set_now, record_property):
    record_property("wi", "add-weekly-reading-summary#1.3")
    set_now(NOW)

    weeks = site.summary(site.register("reader"))["weeks"]

    assert [week["start"] for week in weeks] == STARTS
    assert [week["end"] for week in weeks] == [
        (date.fromisoformat(start) + timedelta(days=6)).isoformat() for start in STARTS
    ]


def test_past_reads_fall_into_their_own_weeks(site, session, set_now, record_property):
    record_property("wi", "add-weekly-reading-summary#1.3")
    set_now(NOW)
    writer, reader = site.register("writer"), site.register("reader")
    for weeks_ago in (1, 3, 3, 7):
        _put_read(session, site, "reader", site.create(writer), NOW - timedelta(weeks=weeks_ago))

    assert _counts(site.summary(reader)) == [0, 1, 0, 2, 0, 0, 0, 1]


def test_week_changes_at_monday_midnight_in_turkey(site, session, set_now, record_property):
    record_property("wi", "add-weekly-reading-summary#1.3")
    set_now(NOW)
    writer, reader = site.register("writer"), site.register("reader")
    # Pazar 23:59:59 ve Pazartesi 00:00 Türkiye saati (UTC+3).
    sunday = datetime(2026, 3, 15, 20, 59, 59, tzinfo=UTC)
    monday = datetime(2026, 3, 15, 21, 0, tzinfo=UTC)
    _put_read(session, site, "reader", site.create(writer, "sunday"), sunday)
    _put_read(session, site, "reader", site.create(writer, "monday"), monday)

    weeks = site.summary(reader)["weeks"]

    assert weeks[0]["tags"] == _tags(("monday", 1))
    assert weeks[1]["tags"] == _tags(("sunday", 1))


@pytest.mark.parametrize(
    ("moment", "start"),
    [
        (datetime(2026, 3, 15, 20, 59, 59, tzinfo=UTC), "2026-03-09"),
        (datetime(2026, 3, 15, 21, 0, tzinfo=UTC), "2026-03-16"),
    ],
    ids=["sunday-night", "monday-midnight"],
)
def test_current_week_follows_turkey_time(site, set_now, record_property, moment, start):
    record_property("wi", "add-weekly-reading-summary#1.3")
    set_now(moment)

    assert site.summary(site.register("reader"))["weeks"][0]["start"] == start


def test_reads_older_than_eight_weeks_are_left_out(site, session, set_now, record_property):
    record_property("wi", "add-weekly-reading-summary#1.3")
    set_now(NOW)
    writer, reader = site.register("writer"), site.register("reader")
    # En eski haftanın ilk anı: 26 Ocak 00:00 Türkiye saati.
    oldest = datetime(2026, 1, 25, 21, 0, tzinfo=UTC)
    _put_read(session, site, "reader", site.create(writer, "inside"), oldest)
    _put_read(session, site, "reader", site.create(writer, "outside"), oldest - timedelta(seconds=1))

    weeks = site.summary(reader)["weeks"]

    assert [week["articlesCount"] for week in weeks] == [0, 0, 0, 0, 0, 0, 0, 1]
    assert weeks[7]["tags"] == _tags(("inside", 1))


def test_week_spanning_new_year_is_one_week(site, session, set_now, record_property):
    record_property("wi", "add-weekly-reading-summary#1.3")
    set_now(datetime(2027, 1, 1, 12, 0, tzinfo=UTC))
    writer, reader = site.register("writer"), site.register("reader")
    for read_at in (
        datetime(2026, 12, 27, 12, 0, tzinfo=UTC),
        datetime(2026, 12, 31, 12, 0, tzinfo=UTC),
        datetime(2027, 1, 1, 9, 0, tzinfo=UTC),
    ):
        _put_read(session, site, "reader", site.create(writer), read_at)

    weeks = site.summary(reader)["weeks"]

    assert [(week["start"], week["end"], week["articlesCount"]) for week in weeks[:2]] == [
        ("2026-12-28", "2027-01-03", 2),
        ("2026-12-21", "2026-12-27", 1),
    ]


def test_article_read_again_in_a_later_week_counts_only_there(site, session, record_property):
    record_property("wi", "add-weekly-reading-summary#1.3")
    writer, reader = site.register("writer"), site.register("reader")
    slug = site.create(writer)
    _put_read(session, site, "reader", slug, datetime.now(UTC) - timedelta(weeks=2))
    assert _counts(site.summary(reader)) == [0, 0, 1, 0, 0, 0, 0, 0]

    site.read(slug, reader)

    assert _counts(site.summary(reader)) == [1, 0, 0, 0, 0, 0, 0, 0]


# 1.4: özet okunurken silinen yazı ya da yazar


@pytest.fixture
def committed():
    """Commit edilen veriyle çalışan `Site`; sunucu hatası status olarak döner."""
    site = Site(TestClient(app, raise_server_exceptions=False))
    try:
        yield site
    finally:
        with get_engine().begin() as conn:
            ids = list(conn.scalars(select(User.id).where(User.username.in_(site.usernames))))
            conn.execute(delete(Article).where(Article.author_id.in_(ids)))
            conn.execute(delete(User).where(User.id.in_(ids)))


@pytest.mark.parametrize("moment", ["before_cursor_execute", "after_cursor_execute"], ids=["before", "after"])
@pytest.mark.parametrize("target", ["trashed-article", "purged-article", "author"])
def test_deletion_while_summary_is_read_gives_no_server_error(committed, record_property, target, moment):
    record_property("wi", "add-weekly-reading-summary#1.4")
    writer, other = committed.register("writer"), committed.register("other")
    reader = committed.register("reader")
    victim, kept = committed.create(writer, "gone"), committed.create(other, "kept")
    committed.read(victim, reader)
    committed.read(kept, reader)
    engine = get_engine()
    fired = []

    def remove(conn, cursor, statement, parameters, context, executemany):
        # `users.keep_reading_history` sütunu eşleşmez; yalnızca `reading_history` tablosunu okuyan sorgu eşleşir.
        sql = statement.lower()
        if fired or not sql.lstrip().startswith(("select", "with")) or not re.search(r"\breading_history\b", sql):
            return
        fired.append(True)
        with engine.begin() as rival:
            if target == "trashed-article":
                rival.execute(update(Article).where(Article.slug == victim).values(deleted_at=datetime.now(UTC)))
            else:
                rival.execute(delete(Article).where(Article.slug == victim))
            if target == "author":
                rival.execute(delete(User).where(User.username == committed.name("writer")))

    event.listen(engine, moment, remove)
    try:
        response = committed.client.get(PATH, headers=reader)
    finally:
        event.remove(engine, moment, remove)

    assert response.status_code == 200
    assert fired == [True]
    week = response.json()["weeks"][0]
    # Cevap silmeden önceki ya da sonraki durumu bütün olarak anlatır.
    before = (
        2,
        _tags(("gone", 1), ("kept", 1)),
        [{"username": committed.name(name), "count": 1} for name in ("other", "writer")],
    )
    after = (1, _tags(("kept", 1)), [{"username": committed.name("other"), "count": 1}])
    assert (week["articlesCount"], week["tags"], week["authors"]) in (before, after)
