"""`article` bildirimi: doğrudan yayımlama, taslak yayımlama, zamanlanmış yayın ve bildirimin kalıcılığı."""
from datetime import UTC, datetime

import pytest
from sqlalchemy import update

from conduit.models.article import Article

PASSWORD = "jakejake"
FUTURE = "2099-01-15T12:30:00Z"


def _register(client, username):
    """Kullanıcıyı kaydeder ve `Authorization` header'ını döner."""
    user = {"username": username, "email": f"{username}@jake.jake", "password": PASSWORD}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _follow(client, headers, username, method="POST"):
    assert client.request(method, f"/api/profiles/{username}/follow", headers=headers).status_code == 200


def _block(client, headers, username):
    assert client.post(f"/api/profiles/{username}/block", headers=headers).status_code == 200


def _article(client, headers, title="Ejderhalar", **fields):
    article = {"title": title, "description": "d", "body": "b", **fields}
    response = client.post("/api/articles", headers=headers, json={"article": article})
    assert response.status_code == 201
    return response.json()["article"]["slug"]


def _put(client, headers, slug, **fields):
    response = client.put(f"/api/articles/{slug}", headers=headers, json={"article": fields})
    assert response.status_code == 200
    return response.json()["article"]["slug"]


def _get(client, headers):
    response = client.get("/api/notifications", headers=headers)
    assert response.status_code == 200
    return response.json()


def _mark_read(client, headers):
    assert client.post("/api/notifications/read", headers=headers).status_code == 200


def _export(client, headers):
    response = client.get("/api/user/export", headers=headers)
    assert response.status_code == 200
    return response.json()


def _pair(client):
    """`writer` ve onu takip eden `ali`: `(writer, ali)`."""
    writer, ali = _register(client, "writer"), _register(client, "ali")
    _follow(client, ali, "writer")
    return writer, ali


def _make_due(session, slug):
    """Zamanlanmış makalenin yayın zamanını şu ana alır ve döner; test gerçek zamanı beklemez."""
    publish_at = datetime.now(UTC)
    session.execute(update(Article).where(Article.slug == slug).values(publish_at=publish_at))
    session.commit()
    return publish_at


def _due(client, session, headers, title="Ejderhalar"):
    """Zamanlar ve yayın zamanını getirir: `(slug, yayın zamanı)`."""
    slug = _article(client, headers, title, publishAt=FUTURE)
    return slug, _make_due(session, slug)


def _summary(body):
    """`(tür, eylemi yapan, makale başlığı)` listesi, en yeniden eskiye."""
    return [
        (item["type"], item["actor"]["username"], item["article"] and item["article"]["title"])
        for item in body["notifications"]
    ]


# 1.2: doğrudan yayımlama ve taslak yayımlama


@pytest.mark.parametrize("fields", [{}, {"draft": False}], ids=["draft-omitted", "draft-false"])
def test_published_article_is_notified_to_follower(client, record_property, fields):
    record_property("wi", "add-new-article-notification#1.2")
    writer, ali = _pair(client)

    slug = _article(client, writer, **fields)

    body = _get(client, ali)
    assert body["notificationsCount"] == 1
    assert body["unreadCount"] == 1
    (item,) = body["notifications"]
    assert item["type"] == "article"
    assert item["actor"]["username"] == "writer"
    assert item["article"] == {"slug": slug, "title": "Ejderhalar"}
    assert item["read"] is False


def test_only_followers_are_notified(client, record_property):
    record_property("wi", "add-new-article-notification#1.2")
    writer, ali = _pair(client)
    ayse, other = _register(client, "ayse"), _register(client, "other")
    _follow(client, ayse, "writer")
    # `writer`ın takip ettiği kullanıcı takipçisi değildir.
    _follow(client, writer, "other")

    _article(client, writer)

    assert [_summary(_get(client, user)) for user in (ali, ayse)] == [[("article", "writer", "Ejderhalar")]] * 2
    assert _summary(_get(client, other)) == [("follow", "writer", None)]
    assert "article" not in [item[0] for item in _summary(_get(client, writer))]


def test_draft_is_notified_only_when_published(client, record_property):
    record_property("wi", "add-new-article-notification#1.2")
    writer, ali = _pair(client)
    slug = _article(client, writer, draft=True)
    _put(client, writer, slug, body="taslak hâlâ")
    before = _get(client, ali)

    _put(client, writer, slug, draft=False)

    assert before["notificationsCount"] == 0
    assert _summary(_get(client, ali)) == [("article", "writer", "Ejderhalar")]


def test_publishing_scheduled_draft_by_hand_notifies_once(client, record_property):
    record_property("wi", "add-new-article-notification#1.2")
    writer, ali = _pair(client)
    slug = _article(client, writer, publishAt=FUTURE)

    _put(client, writer, slug, draft=False)

    assert _summary(_get(client, ali)) == [("article", "writer", "Ejderhalar")]


def test_update_of_published_article_does_not_notify_again(client, record_property):
    record_property("wi", "add-new-article-notification#1.2")
    writer, ali = _pair(client)
    slug = _article(client, writer)
    _mark_read(client, ali)

    _put(client, writer, slug, title="Yeni başlık", draft=False)

    body = _get(client, ali)
    assert body["notificationsCount"] == 1
    assert body["unreadCount"] == 0


def test_later_follower_gets_no_notification_for_published_article(client, record_property):
    record_property("wi", "add-new-article-notification#1.2")
    writer, ali = _pair(client)
    _article(client, writer)
    ayse = _register(client, "ayse")

    _follow(client, ayse, "writer")

    assert _get(client, ayse)["notificationsCount"] == 0
    assert _get(client, ali)["notificationsCount"] == 1


def test_unfollow_keeps_old_notification_and_stops_new_ones(client, record_property):
    record_property("wi", "add-new-article-notification#1.2")
    writer, ali = _pair(client)
    _article(client, writer, "İlk")
    _follow(client, ali, "writer", "DELETE")

    _article(client, writer, "İkinci")

    assert _summary(_get(client, ali)) == [("article", "writer", "İlk")]


def test_deleting_article_deletes_its_notification(client, record_property):
    record_property("wi", "add-new-article-notification#1.1")
    writer, ali = _pair(client)
    slug = _article(client, writer)
    assert _get(client, ali)["notificationsCount"] == 1

    assert client.delete(f"/api/articles/{slug}", headers=writer).status_code == 204

    assert _get(client, ali)["notificationsCount"] == 0


# 1.3: zamanı gelen taslaklar


def test_scheduled_article_is_notified_when_due_with_publish_time(client, session, record_property):
    record_property("wi", "add-new-article-notification#1.3")
    writer, ali = _pair(client)
    slug = _article(client, writer, publishAt=FUTURE)
    before = _get(client, ali)

    publish_at = _make_due(session, slug)
    body = _get(client, ali)

    assert before["notificationsCount"] == 0
    assert body["notificationsCount"] == 1
    assert body["unreadCount"] == 1
    (item,) = body["notifications"]
    assert item["type"] == "article"
    assert item["actor"]["username"] == "writer"
    assert item["article"] == {"slug": slug, "title": "Ejderhalar"}
    assert datetime.fromisoformat(item["createdAt"]) == publish_at
    assert item["read"] is False


@pytest.mark.parametrize("trigger", ["article-list", "article", "feed", "tags", "drafts", "export"])
def test_every_publishing_path_creates_one_notification(client, session, record_property, trigger):
    record_property("wi", "add-new-article-notification#1.3")
    writer, ali = _pair(client)
    slug, publish_at = _due(client, session, writer)
    path, headers = {
        "article-list": ("/api/articles", {}),
        "article": (f"/api/articles/{slug}", {}),
        "feed": ("/api/articles/feed", ali),
        "tags": ("/api/tags", {}),
        "drafts": ("/api/articles/drafts", writer),
        "export": ("/api/user/export", writer),
    }[trigger]

    assert client.get(path, headers=headers).status_code == 200
    assert client.get(path, headers=headers).status_code == 200

    body = _get(client, ali)
    assert _summary(body) == [("article", "writer", "Ejderhalar")]
    assert datetime.fromisoformat(body["notifications"][0]["createdAt"]) == publish_at


def test_publishing_due_draft_does_not_notify_for_already_published_articles(client, session, record_property):
    record_property("wi", "add-new-article-notification#1.3")
    writer = _register(client, "writer")
    _article(client, writer, "Eski")
    ali = _register(client, "ali")
    _follow(client, ali, "writer")

    _due(client, session, writer, "Zamanlı")

    assert _summary(_get(client, ali)) == [("article", "writer", "Zamanlı")]


def test_export_has_notification_of_due_article(client, session, record_property):
    record_property("wi", "add-new-article-notification#1.3")
    writer, ali = _pair(client)
    slug, publish_at = _due(client, session, writer)

    (item,) = _export(client, ali)["notifications"]

    assert item["type"] == "article"
    assert item["actor"] == "writer"
    assert item["read"] is False
    assert item["article"] == {"slug": slug, "title": "Ejderhalar"}
    assert datetime.fromisoformat(item["createdAt"]) == publish_at


# 1.4: bildirim listesi, okunmuş yapma, takip, takibi bırakma ve engelleme


def test_mark_read_publishes_due_draft_first(client, session, record_property):
    record_property("wi", "add-new-article-notification#1.4")
    writer, ali = _pair(client)
    _due(client, session, writer)

    _mark_read(client, ali)

    body = _get(client, ali)
    assert body["notificationsCount"] == 1
    assert body["unreadCount"] == 0


def test_follow_after_publish_time_gets_no_notification(client, session, record_property):
    record_property("wi", "add-new-article-notification#1.4")
    writer, ali = _pair(client)
    ayse = _register(client, "ayse")
    _due(client, session, writer)

    _follow(client, ayse, "writer")

    assert _get(client, ayse)["notificationsCount"] == 0
    assert _summary(_get(client, ali)) == [("article", "writer", "Ejderhalar")]


def test_unfollow_after_publish_time_keeps_notification(client, session, record_property):
    record_property("wi", "add-new-article-notification#1.4")
    writer, ali = _pair(client)
    _due(client, session, writer)

    _follow(client, ali, "writer", "DELETE")

    assert _summary(_get(client, ali)) == [("article", "writer", "Ejderhalar")]


def test_block_after_publish_time_keeps_notification_in_both_directions(client, session, record_property):
    record_property("wi", "add-new-article-notification#1.4")
    writer, ali = _pair(client)
    ayse = _register(client, "ayse")
    _follow(client, ayse, "writer")
    _due(client, session, writer)

    _block(client, writer, "ali")
    _block(client, ayse, "writer")

    for user in (ali, ayse):
        assert _summary(_get(client, user)) == [("article", "writer", "Ejderhalar")]
