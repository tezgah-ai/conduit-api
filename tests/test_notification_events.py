"""Takip, favori, yorum ve silme işlemlerinin bildirim kayıtlarına etkisi."""
import pytest
from sqlalchemy import select, update
from sqlalchemy.orm import aliased


def _register(client, username):
    """Kullanıcıyı kaydeder ve `Authorization` header'ını döner."""
    user = {"username": username, "email": f"{username}@jake.jake", "password": "jakejake"}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _article(client, headers, title="How to train your dragon"):
    article = {"title": title, "description": "d", "body": "b"}
    response = client.post("/api/articles", headers=headers, json={"article": article})
    assert response.status_code == 201
    return response.json()["article"]["slug"]


def _comment(client, headers, slug, body="yorum"):
    response = client.post(f"/api/articles/{slug}/comments", headers=headers, json={"comment": {"body": body}})
    assert response.status_code == 201
    return response.json()["comment"]["id"]


def _follow(client, headers, username, method="POST"):
    assert client.request(method, f"/api/profiles/{username}/follow", headers=headers).status_code == 200


def _favorite(client, headers, slug, method="POST"):
    assert client.request(method, f"/api/articles/{slug}/favorite", headers=headers).status_code == 200


def _notifications(connection):
    """Bütün kayıtlar, oluşma sırasıyla: `(alıcı, eylemi yapan, tür, makale slug'ı, yorum id'si)`."""
    from conduit.models.article import Article
    from conduit.models.notification import Notification
    from conduit.models.user import User

    recipient, actor = aliased(User), aliased(User)
    query = (
        select(recipient.username, actor.username, Notification.type, Article.slug, Notification.comment_id)
        .select_from(Notification)
        .join(recipient, recipient.id == Notification.recipient_id)
        .join(actor, actor.id == Notification.actor_id)
        .outerjoin(Article, Article.id == Notification.article_id)
        .order_by(Notification.id)
    )
    return [tuple(row) for row in connection.execute(query)]


def _states(connection):
    from conduit.models.notification import Notification

    query = select(Notification.id, Notification.created_at, Notification.read).order_by(Notification.id)
    return [tuple(row) for row in connection.execute(query)]


def _mark_all_read(connection):
    from conduit.models.notification import Notification

    connection.execute(update(Notification).values(read=True))


def _setup(client):
    """`writer` ve makalesi, `ali` ve `ayse`: `(writer, ali, ayse, slug)`."""
    writer, ali, ayse = (_register(client, name) for name in ("writer", "ali", "ayse"))
    return writer, ali, ayse, _article(client, writer)


# 1.2: oluşturma


def test_follow_notifies_followed_user(client, connection, record_property):
    record_property("wi", "add-notifications#1.2")
    _, ali, _, _ = _setup(client)

    _follow(client, ali, "writer")

    assert _notifications(connection) == [("writer", "ali", "follow", None, None)]


def test_favorite_and_comments_notify_article_author(client, connection, record_property):
    record_property("wi", "add-notifications#1.2")
    _, ali, _, slug = _setup(client)

    _favorite(client, ali, slug)
    first = _comment(client, ali, slug)
    second = _comment(client, ali, slug)

    assert _notifications(connection) == [
        ("writer", "ali", "favorite", slug, None),
        ("writer", "ali", "comment", slug, first),
        ("writer", "ali", "comment", slug, second),
    ]


def test_actions_on_own_article_and_self_follow_do_not_notify(client, connection, record_property):
    record_property("wi", "add-notifications#1.2")
    writer, _, _, slug = _setup(client)

    _comment(client, writer, slug)
    _favorite(client, writer, slug)
    _follow(client, writer, "writer")

    assert _notifications(connection) == []


def test_repeated_follow_and_favorite_leave_notifications_unchanged(client, connection, record_property):
    record_property("wi", "add-notifications#1.2")
    _, ali, _, slug = _setup(client)
    _follow(client, ali, "writer")
    _favorite(client, ali, slug)
    _mark_all_read(connection)
    before = _states(connection)

    _follow(client, ali, "writer")
    _favorite(client, ali, slug)

    assert len(before) == 2
    assert _states(connection) == before


def test_failed_comment_does_not_notify(client, connection, record_property):
    record_property("wi", "add-notifications#1.2")
    _, ali, _, slug = _setup(client)

    response = client.post(f"/api/articles/{slug}/comments", headers=ali, json={"comment": {"body": ""}})

    assert response.status_code == 422
    assert _notifications(connection) == []


# 1.3: geri alma ve silme


def test_unfollow_deletes_only_that_follow_notification(client, connection, record_property):
    record_property("wi", "add-notifications#1.3")
    writer, ali, ayse, slug = _setup(client)
    _follow(client, ali, "writer")
    _follow(client, ayse, "writer")
    _follow(client, ali, "ayse")
    _favorite(client, ali, slug)

    _follow(client, ali, "writer", "DELETE")

    assert _notifications(connection) == [
        ("writer", "ayse", "follow", None, None),
        ("ayse", "ali", "follow", None, None),
        ("writer", "ali", "favorite", slug, None),
    ]


def test_unfavorite_deletes_only_that_favorite_notification(client, connection, record_property):
    record_property("wi", "add-notifications#1.3")
    writer, ali, ayse, slug = _setup(client)
    other = _article(client, writer, "Other")
    _favorite(client, ali, slug)
    _favorite(client, ayse, slug)
    _favorite(client, ali, other)
    comment = _comment(client, ali, slug)

    _favorite(client, ali, slug, "DELETE")

    assert _notifications(connection) == [
        ("writer", "ayse", "favorite", slug, None),
        ("writer", "ali", "favorite", other, None),
        ("writer", "ali", "comment", slug, comment),
    ]


def test_deleting_comment_deletes_only_its_notification(client, connection, record_property):
    record_property("wi", "add-notifications#1.3")
    _, ali, _, slug = _setup(client)
    first = _comment(client, ali, slug, "ilk")
    second = _comment(client, ali, slug, "ikinci")

    assert client.delete(f"/api/articles/{slug}/comments/{first}", headers=ali).status_code == 204

    assert _notifications(connection) == [("writer", "ali", "comment", slug, second)]


def test_deleting_article_hides_only_its_notifications(client, record_property):
    record_property("wi", "add-notifications#1.3")
    writer, ali, _, slug = _setup(client)
    other = _article(client, writer, "Other")
    _follow(client, ali, "writer")
    _comment(client, ali, slug)
    _favorite(client, ali, slug)
    _favorite(client, ali, other)

    assert client.delete(f"/api/articles/{slug}", headers=writer).status_code == 204

    body = client.get("/api/notifications", headers=writer).json()
    shown = [(item["type"], item["article"] and item["article"]["slug"]) for item in body["notifications"]]
    assert sorted(shown) == [("favorite", other), ("follow", None)]
    assert (body["notificationsCount"], body["unreadCount"]) == (2, 2)


@pytest.mark.parametrize("kind", ["follow", "favorite"])
def test_redoing_an_undone_action_creates_a_new_unread_notification(client, connection, record_property, kind):
    record_property("wi", "add-notifications#1.3")
    _, ali, _, slug = _setup(client)
    act, target = (_follow, "writer") if kind == "follow" else (_favorite, slug)
    act(client, ali, target)
    _mark_all_read(connection)
    act(client, ali, target, "DELETE")

    act(client, ali, target)

    assert [read for _, _, read in _states(connection)] == [False]


def test_hiding_comment_keeps_its_notification(client, connection, record_property):
    record_property("wi", "add-notifications#1.3")
    writer, ali, _, slug = _setup(client)
    comment = _comment(client, ali, slug)

    assert client.post(f"/api/articles/{slug}/comments/{comment}/hide", headers=writer).status_code == 200

    assert _notifications(connection) == [("writer", "ali", "comment", slug, comment)]
