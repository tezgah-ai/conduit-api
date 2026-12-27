"""`article` bildiriminin tekilliği (partial unique index) ve takipçi sayısından bağımsız yazılması."""
import pytest
from sqlalchemy import event, select
from sqlalchemy.exc import IntegrityError


def _data(session):
    """Yazar, iki takipçi ve yazarın iki makalesi."""
    from conduit.models.article import Article
    from conduit.models.user import User

    writer, ali, ayse = (
        User(username=name, email=f"{name}@jake.jake", password_hash="x")
        for name in ("yeni-yazar", "yeni-ali", "yeni-ayse")
    )
    first, second = (
        Article(slug=slug, title="t", description="d", body="b", tag_list=[], author=writer)
        for slug in ("yeni-ilk", "yeni-ikinci")
    )
    session.add_all([writer, ali, ayse, first, second])
    session.commit()
    return writer, ali, ayse, first, second


def _add(session, recipient, actor, kind, article):
    from conduit.models.notification import Notification

    session.add(Notification(recipient_id=recipient.id, actor_id=actor.id, type=kind, article_id=article.id))
    session.commit()


def test_database_rejects_second_article_notification_for_same_recipient(session, record_property):
    record_property("wi", "add-new-article-notification#1.1")
    writer, ali, _, first, _ = _data(session)
    _add(session, ali, writer, "article", first)

    with pytest.raises(IntegrityError):
        _add(session, ali, writer, "article", first)


def test_unique_index_covers_only_same_recipient_article_and_type(session, record_property):
    record_property("wi", "add-new-article-notification#1.1")
    from conduit.models.notification import Notification

    writer, ali, ayse, first, second = _data(session)

    _add(session, ali, writer, "article", first)
    _add(session, ayse, writer, "article", first)
    _add(session, ali, writer, "article", second)
    _add(session, ali, writer, "mention", first)
    _add(session, ali, writer, "mention", first)

    kinds = sorted(session.scalars(select(Notification.type)))
    assert kinds == ["article", "article", "article", "mention", "mention"]


def _register(client, username):
    user = {"username": username, "email": f"{username}@jake.jake", "password": "jakejake"}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def test_statement_count_does_not_grow_with_followers(client, connection, record_property):
    record_property("wi", "add-new-article-notification#1.1")
    writer = _register(client, "writer")
    followers = []

    def add_followers(*names):
        for name in names:
            headers = _register(client, name)
            assert client.post("/api/profiles/writer/follow", headers=headers).status_code == 200
            followers.append(headers)

    def publish(title):
        statements = []

        def count(conn, cursor, statement, parameters, context, executemany):
            statements.append(statement)

        event.listen(connection, "before_cursor_execute", count)
        try:
            article = {"title": title, "description": "d", "body": "b"}
            response = client.post("/api/articles", headers=writer, json={"article": article})
        finally:
            event.remove(connection, "before_cursor_execute", count)
        assert response.status_code == 201
        return len(statements)

    add_followers("f0")
    few = publish("ilk")
    add_followers("f1", "f2", "f3", "f4")

    many = publish("ikinci")

    counts = [client.get("/api/notifications", headers=h).json()["notificationsCount"] for h in followers]
    assert counts == [2, 1, 1, 1, 1]
    assert many <= few
