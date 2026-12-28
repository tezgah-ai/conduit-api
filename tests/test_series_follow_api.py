"""Seri takibi: `.../series/follow`, serinin yeni yazı bildirimi, engelleme, hesap silme ve takipçi sayısı."""
from datetime import UTC, datetime

import pytest
from sqlalchemy import event, func, select, update

from conduit.models.article import Article

PASSWORD = "jakejake"
FUTURE = "2099-01-15T12:30:00Z"
# Zamanı gelmiş makalenin yayın zamanı.
DUE = datetime(2002, 1, 1, tzinfo=UTC)
ARTICLE_NOT_FOUND = {"errors": {"article": ["not found"]}}
SERIES_NOT_FOUND = {"errors": {"series": ["not found"]}}
BLOCKED = {"errors": {"series": ["blocked"]}}
FOLLOWING = {"series": {"following": True}}
NOT_FOLLOWING = {"series": {"following": False}}


def _register(client, username):
    user = {"username": username, "email": f"{username}@jake.jake", "password": PASSWORD}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _create(client, headers, title, series="Go dersleri", **fields):
    article = {"title": title, "description": "d", "body": "b", "series": series, **fields}
    response = client.post("/api/articles", headers=headers, json={"article": article})
    assert response.status_code == 201
    return response.json()["article"]["slug"]


def _update(client, headers, slug, **article):
    response = client.put(f"/api/articles/{slug}", headers=headers, json={"article": article})
    assert response.status_code == 200


def _url(slug):
    return f"/api/articles/{slug}/series/follow"


def _call(client, method, slug, headers):
    response = client.request(method, _url(slug), headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def _follow(client, slug, headers):
    assert _call(client, "POST", slug, headers) == FOLLOWING


def _notifications(client, headers):
    response = client.get("/api/notifications", headers=headers)
    assert response.status_code == 200
    return response.json()["notifications"]


def _notified(client, headers):
    """Bildirilen makalelerin başlıkları; sıralı."""
    return sorted(item["article"]["title"] for item in _notifications(client, headers) if item["type"] == "article")


def _block(client, headers, username):
    assert client.post(f"/api/profiles/{username}/block", headers=headers).status_code == 200


def _delete_account(client, headers):
    response = client.request("DELETE", "/api/user", headers=headers, json={"user": {"password": PASSWORD}})
    assert response.status_code == 204


def _make_due(session, slug):
    session.execute(update(Article).where(Article.slug == slug).values(publish_at=DUE))
    session.commit()


def _follow_rows(session):
    from conduit.models.series_follow import SeriesFollow

    return session.scalar(select(func.count()).select_from(SeriesFollow))


def _stats(client, headers):
    response = client.get("/api/user/article-stats", headers=headers)
    assert response.status_code == 200
    return {item["title"]: item["seriesFollowersCount"] for item in response.json()["articles"]}


@pytest.fixture
def people(client):
    """Seri yazarı `ali` ve okuyucular `ayse`, `veli`."""
    return {name: _register(client, name) for name in ("ali", "ayse", "veli")}


# 1.2: endpoint'ler


def test_follow_and_unfollow_are_repeatable_and_belong_to_the_user(client, people, record_property):
    record_property("wi", "add-series-follow-notifications#1.2")
    slug = _create(client, people["ali"], "A")
    ayse = people["ayse"]

    assert _call(client, "GET", slug, ayse) == NOT_FOLLOWING
    assert _call(client, "POST", slug, ayse) == FOLLOWING
    assert _call(client, "POST", slug, ayse) == FOLLOWING
    assert _call(client, "GET", slug, ayse) == FOLLOWING
    assert _call(client, "GET", slug, people["veli"]) == NOT_FOLLOWING
    assert client.get("/api/profiles/ali", headers=ayse).json()["profile"]["following"] is False
    assert _call(client, "DELETE", slug, ayse) == NOT_FOLLOWING
    assert _call(client, "DELETE", slug, ayse) == NOT_FOLLOWING
    assert _call(client, "GET", slug, ayse) == NOT_FOLLOWING


def test_follow_belongs_to_author_and_series_name_not_to_the_article(client, people, record_property):
    record_property("wi", "add-series-follow-notifications#1.2")
    first = _create(client, people["ali"], "A", series="İleri Go")
    same = _create(client, people["ali"], "B", series="ileri  go")
    other = _create(client, people["ali"], "C", series="Rust notları")
    foreign = _create(client, people["veli"], "D", series="İleri Go")
    ayse = people["ayse"]

    _follow(client, first, ayse)

    assert _call(client, "GET", same, ayse) == FOLLOWING
    assert _call(client, "GET", other, ayse) == NOT_FOLLOWING
    assert _call(client, "GET", foreign, ayse) == NOT_FOLLOWING
    assert _call(client, "DELETE", same, ayse) == NOT_FOLLOWING
    assert _call(client, "GET", first, ayse) == NOT_FOLLOWING


def test_own_series_follow_is_not_recorded(client, session, people, record_property):
    record_property("wi", "add-series-follow-notifications#1.2")
    slug = _create(client, people["ali"], "A")

    assert _call(client, "POST", slug, people["ali"]) == NOT_FOLLOWING
    assert _call(client, "GET", slug, people["ali"]) == NOT_FOLLOWING
    assert _follow_rows(session) == 0


@pytest.mark.parametrize("method", ["GET", "POST", "DELETE"])
@pytest.mark.parametrize(
    ("headers", "message"),
    [({}, "is missing"), ({"Authorization": "Token abc.def.ghi"}, "is invalid")],
    ids=["no-token", "bad-token"],
)
def test_token_is_checked_first(client, record_property, method, headers, message):
    record_property("wi", "add-series-follow-notifications#1.2")

    response = client.request(method, _url("no-such-article"), headers=headers)

    assert response.status_code == 401
    assert response.json() == {"errors": {"token": [message]}}


@pytest.mark.parametrize("method", ["GET", "POST", "DELETE"])
@pytest.mark.parametrize("kind", ["unknown", "draft", "scheduled", "deleted", "no-series"])
def test_missing_unpublished_or_seriesless_article_is_not_found(client, people, record_property, method, kind):
    record_property("wi", "add-series-follow-notifications#1.2")
    if kind == "unknown":
        slug = "no-such-article"
    else:
        fields = {
            "draft": {"draft": True},
            "scheduled": {"publishAt": FUTURE},
            "deleted": {},
            "no-series": {"series": None},
        }[kind]
        slug = _create(client, people["ali"], "Gizli", **fields)
        if kind == "deleted":
            assert client.delete(f"/api/articles/{slug}", headers=people["ali"]).status_code == 204

    response = client.request(method, _url(slug), headers=people["ayse"])

    assert response.status_code == 404
    assert response.json() == (SERIES_NOT_FOUND if kind == "no-series" else ARTICLE_NOT_FOUND)


@pytest.mark.parametrize("blocker", ["ayse", "ali"])
def test_follow_is_forbidden_while_either_side_blocks(client, session, people, record_property, blocker):
    record_property("wi", "add-series-follow-notifications#1.2")
    slug = _create(client, people["ali"], "A")
    _block(client, people[blocker], "ali" if blocker == "ayse" else "ayse")

    response = client.post(_url(slug), headers=people["ayse"])

    assert response.status_code == 403
    assert response.json() == BLOCKED
    assert _follow_rows(session) == 0


def test_due_article_is_published_before_follow_and_not_notified(client, session, people, record_property):
    record_property("wi", "add-series-follow-notifications#1.2")
    slug = _create(client, people["ali"], "A")
    due = _create(client, people["ali"], "Zamanı gelen", publishAt=FUTURE)
    _make_due(session, due)

    _follow(client, slug, people["ayse"])

    assert _notified(client, people["ayse"]) == []


def test_due_article_is_published_before_unfollow_and_notified(client, session, people, record_property):
    record_property("wi", "add-series-follow-notifications#1.2")
    slug = _create(client, people["ali"], "A")
    _follow(client, slug, people["ayse"])
    due = _create(client, people["ali"], "Zamanı gelen", publishAt=FUTURE)
    _make_due(session, due)

    assert _call(client, "DELETE", slug, people["ayse"]) == NOT_FOLLOWING

    assert _notified(client, people["ayse"]) == ["Zamanı gelen"]


# 1.3: bildirim alıcıları


def test_author_and_series_followers_each_get_one_notification(client, people, record_property):
    record_property("wi", "add-series-follow-notifications#1.3")
    both, nobody = _register(client, "both"), _register(client, "nobody")
    slug = _create(client, people["ali"], "A")
    for headers in (people["ayse"], both):
        _follow(client, slug, headers)
    for headers in (people["veli"], both):
        assert client.post("/api/profiles/ali/follow", headers=headers).status_code == 200

    new = _create(client, people["ali"], "Yeni")

    for headers in (people["ayse"], people["veli"], both):
        assert _notified(client, headers) == ["Yeni"]
    assert _notified(client, nobody) == []
    assert _notified(client, people["ali"]) == []
    [notification] = [item for item in _notifications(client, people["ayse"]) if item["type"] == "article"]
    assert notification["actor"]["username"] == "ali"
    assert notification["article"] == {"slug": new, "title": "Yeni"}
    assert notification["read"] is False


def test_only_the_followed_series_of_that_author_is_notified(client, people, record_property):
    record_property("wi", "add-series-follow-notifications#1.3")
    slug = _create(client, people["ali"], "A", series="İleri Go")
    _create(client, people["ali"], "Eski", series="İleri Go")
    _follow(client, slug, people["ayse"])

    _create(client, people["ali"], "Aynı seri", series="ileri  go")
    _create(client, people["ali"], "Başka seri", series="Rust notları")
    _create(client, people["ali"], "Serisiz", series=None)
    _create(client, people["veli"], "Başkasının", series="İleri Go")

    assert _notified(client, people["ayse"]) == ["Aynı seri"]


def test_series_follower_is_notified_when_draft_is_published(client, people, record_property):
    record_property("wi", "add-series-follow-notifications#1.3")
    slug = _create(client, people["ali"], "A")
    _follow(client, slug, people["ayse"])
    draft = _create(client, people["ali"], "Taslak", draft=True)

    assert _notified(client, people["ayse"]) == []
    _update(client, people["ali"], draft, draft=False)
    assert _notified(client, people["ayse"]) == ["Taslak"]


def test_series_follower_is_notified_of_due_article_at_publish_time(client, session, people, record_property):
    record_property("wi", "add-series-follow-notifications#1.3")
    slug = _create(client, people["ali"], "A")
    _follow(client, slug, people["ayse"])
    due = _create(client, people["ali"], "Zamanlanan", publishAt=FUTURE)
    _make_due(session, due)

    [notification] = _notifications(client, people["ayse"])

    assert notification["type"] == "article"
    assert datetime.fromisoformat(notification["createdAt"].replace("Z", "+00:00")) == DUE


def test_follow_stays_with_the_old_series_name(client, people, record_property):
    record_property("wi", "add-series-follow-notifications#1.3")
    slug = _create(client, people["ali"], "A")
    _follow(client, slug, people["ayse"])
    _update(client, people["ali"], slug, series="Rust notları")

    _create(client, people["ali"], "Yeni ad", series="Rust notları")
    _create(client, people["ali"], "Eski ad", series="Go dersleri")

    assert _notified(client, people["ayse"]) == ["Eski ad"]
    assert _call(client, "GET", slug, people["ayse"]) == NOT_FOLLOWING


def test_follow_survives_author_username_change(client, people, record_property):
    record_property("wi", "add-series-follow-notifications#1.3")
    slug = _create(client, people["ali"], "A")
    _follow(client, slug, people["ayse"])
    response = client.put("/api/user", headers=people["ali"], json={"user": {"username": "ali-yeni"}})
    assert response.status_code == 200

    _create(client, people["ali"], "Yeni")

    [notification] = _notifications(client, people["ayse"])
    assert notification["actor"]["username"] == "ali-yeni"


# 1.4: engelleme ve hesap silme


@pytest.mark.parametrize("blocker", ["ayse", "ali"])
def test_block_removes_series_follows_in_both_directions(client, session, people, record_property, blocker):
    record_property("wi", "add-series-follow-notifications#1.4")
    of_ali = _create(client, people["ali"], "A")
    of_ayse = _create(client, people["ayse"], "B")
    of_veli = _create(client, people["veli"], "C")
    _follow(client, of_ali, people["ayse"])
    _follow(client, of_ayse, people["ali"])
    _follow(client, of_veli, people["ayse"])

    _block(client, people[blocker], "ali" if blocker == "ayse" else "ayse")

    assert _call(client, "GET", of_ali, people["ayse"]) == NOT_FOLLOWING
    assert _call(client, "GET", of_ayse, people["ali"]) == NOT_FOLLOWING
    assert _call(client, "GET", of_veli, people["ayse"]) == FOLLOWING
    assert _follow_rows(session) == 1
    _create(client, people["ali"], "Yeni")
    assert _notified(client, people["ayse"]) == []


@pytest.mark.parametrize("gone", ["ayse", "ali"], ids=["follower", "author"])
def test_account_deletion_removes_series_follows(client, session, people, record_property, gone):
    record_property("wi", "add-series-follow-notifications#1.4")
    of_ali = _create(client, people["ali"], "A")
    of_veli = _create(client, people["veli"], "C")
    _follow(client, of_ali, people["ayse"])
    _follow(client, of_veli, people["ali"])
    _follow(client, of_veli, people["ayse"])

    _delete_account(client, people[gone])

    # `ayse`: yalnızca `ali`nin `veli` takibi kalır; `ali`: yalnızca `ayse`nin `veli` takibi kalır.
    assert _follow_rows(session) == 1


def test_publishing_works_after_series_follower_deletes_account(client, people, record_property):
    record_property("wi", "add-series-follow-notifications#1.4")
    slug = _create(client, people["ali"], "A")
    _follow(client, slug, people["ayse"])

    _delete_account(client, people["ayse"])

    _create(client, people["ali"], "Yeni")


# 1.5: eski bildirimler ve sonradan seriye giren yazılar


def test_published_article_moved_into_followed_series_is_not_notified(client, people, record_property):
    record_property("wi", "add-series-follow-notifications#1.5")
    slug = _create(client, people["ali"], "A")
    outside = _create(client, people["ali"], "Dışarıdaki", series=None)
    _follow(client, slug, people["ayse"])

    _update(client, people["ali"], outside, series="Go dersleri")

    assert _notified(client, people["ayse"]) == []


def test_notification_stays_when_article_leaves_the_series(client, people, record_property):
    record_property("wi", "add-series-follow-notifications#1.5")
    slug = _create(client, people["ali"], "A")
    _follow(client, slug, people["ayse"])
    new = _create(client, people["ali"], "Yeni")

    _update(client, people["ali"], new, series=None)

    assert _notified(client, people["ayse"]) == ["Yeni"]


def test_unfollow_keeps_old_notifications(client, people, record_property):
    record_property("wi", "add-series-follow-notifications#1.5")
    slug = _create(client, people["ali"], "A")
    _follow(client, slug, people["ayse"])
    _create(client, people["ali"], "Yeni")

    assert _call(client, "DELETE", slug, people["ayse"]) == NOT_FOLLOWING

    assert _notified(client, people["ayse"]) == ["Yeni"]


def test_follower_is_notified_after_all_series_articles_were_deleted(client, people, record_property):
    record_property("wi", "add-series-follow-notifications#1.5")
    slug = _create(client, people["ali"], "A")
    _follow(client, slug, people["ayse"])
    assert client.delete(f"/api/articles/{slug}", headers=people["ali"]).status_code == 204

    _create(client, people["ali"], "Yeni")

    assert _notified(client, people["ayse"]) == ["Yeni"]


# 1.7: istatistikteki takipçi sayısı


def test_stats_count_followers_of_each_articles_series(client, people, record_property):
    record_property("wi", "add-series-follow-notifications#1.7")
    slug = _create(client, people["ali"], "A", series="İleri Go")
    _create(client, people["ali"], "B", series="ileri  go")
    _create(client, people["ali"], "C", series="Rust notları")
    _create(client, people["ali"], "D", series=None)
    foreign = _create(client, people["veli"], "E", series="Rust notları")
    for name in ("ayse", "veli"):
        _follow(client, slug, people[name])
    _follow(client, foreign, people["ayse"])

    assert _stats(client, people["ali"]) == {"A": 2, "B": 2, "C": 0, "D": None}


def test_stats_leave_out_followers_who_left(client, people, record_property):
    record_property("wi", "add-series-follow-notifications#1.7")
    third = _register(client, "third")
    slug = _create(client, people["ali"], "A")
    for headers in (people["ayse"], people["veli"], third):
        _follow(client, slug, headers)
    assert _stats(client, people["ali"]) == {"A": 3}

    assert _call(client, "DELETE", slug, people["ayse"]) == NOT_FOLLOWING
    _block(client, people["ali"], "veli")
    _delete_account(client, third)

    assert _stats(client, people["ali"]) == {"A": 0}


def test_stats_query_count_does_not_grow_with_series_count(client, connection, people, record_property):
    record_property("wi", "add-series-follow-notifications#1.7")

    def add_article(number):
        slug = _create(client, people["ali"], f"makale {number}", series=f"seri {number}")
        _follow(client, slug, people["ayse"])

    def statements_of_listing(expected_count):
        statements = []

        def remember(conn, cursor, statement, parameters, context, executemany):
            statements.append(statement)

        event.listen(connection, "before_cursor_execute", remember)
        try:
            counts = _stats(client, people["ali"])
        finally:
            event.remove(connection, "before_cursor_execute", remember)
        assert list(counts.values()) == [1] * expected_count
        return len(statements)

    add_article(0)
    with_one = statements_of_listing(1)
    for number in range(1, 6):
        add_article(number)

    assert statements_of_listing(6) == with_one
