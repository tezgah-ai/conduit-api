"""Dışa aktarma: `reminders` alanı."""
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update

from conduit.models.article import Article

CHANGE = "add-article-reminders"


def _register(client, username):
    user = {"username": username, "email": f"{username}@jake.jake", "password": "jakejake"}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _create(client, headers, title):
    article = {"title": title, "description": "d", "body": "b"}
    response = client.post("/api/articles", headers=headers, json={"article": article})
    assert response.status_code == 201
    return response.json()["article"]["slug"]


def _remind(client, headers, slug, days=1):
    moment = (datetime.now(UTC) + timedelta(days=days)).replace(microsecond=0)
    body = {"reminder": {"remindAt": moment.isoformat()}}
    response = client.put(f"/api/articles/{slug}/reminder", headers=headers, json=body)
    assert response.status_code == 200
    return moment


def _export(client, headers):
    response = client.get("/api/user/export", headers=headers)
    assert response.status_code == 200
    return response.json()


def test_export_has_only_own_pending_reminders_of_visible_articles(client, record_property):
    record_property("wi", f"{CHANGE}#1.6")
    ali, ayse = _register(client, "ali"), _register(client, "ayse")
    kept, deleted, others = (_create(client, ayse, title) for title in ("Kalan", "Silinen", "Baskasinin"))
    moment = _remind(client, ali, kept)
    _remind(client, ali, deleted)
    _remind(client, ayse, others)
    assert client.delete(f"/api/articles/{deleted}", headers=ayse).status_code == 204

    [item] = _export(client, ali)["reminders"]

    assert set(item) == {"remindAt", "article"}
    assert datetime.fromisoformat(item["remindAt"]) == moment
    assert item["article"] == {"slug": kept, "title": "Kalan"}


def test_export_delivers_due_reminder_as_notification(client, connection, record_property):
    record_property("wi", f"{CHANGE}#1.6")
    from conduit.models.article_reminder import ArticleReminder

    ali = _register(client, "ali")
    slug = _create(client, ali, "Zamani gelen")
    _remind(client, ali, slug)
    article_id = select(Article.id).where(Article.slug == slug).scalar_subquery()
    past = datetime.now(UTC) - timedelta(minutes=1)
    connection.execute(
        update(ArticleReminder).where(ArticleReminder.article_id == article_id).values(remind_at=past)
    )

    body = _export(client, ali)

    assert [item["type"] for item in body["notifications"]] == ["reminder"]
    assert body["reminders"] == []
