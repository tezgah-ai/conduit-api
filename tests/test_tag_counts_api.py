"""`GET /api/tags` cevabındaki `tagCounts`: etiket başına yayımlanmış makale sayısı."""
from datetime import datetime, timezone

import pytest
from sqlalchemy import delete, update

from conduit.models.article import Article

FUTURE = "2099-01-15T12:30:00Z"


@pytest.fixture(autouse=True)
def no_articles(session):
    """Veritabanında önceden kalan makaleleri testin transaction'ı içinde kaldırır."""
    session.execute(delete(Article))
    session.commit()


def _register(client, username="jake"):
    """Kullanıcıyı kaydeder ve `Authorization` header'ını döner."""
    user = {"username": username, "email": f"{username}@jake.jake", "password": "jakejake"}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _create(client, headers, tags=(), **changes):
    article = {"title": "Başlık", "description": "Açıklama", "body": "Gövde", "tagList": list(tags), **changes}
    response = client.post("/api/articles", headers=headers, json={"article": article})
    assert response.status_code == 201
    return response.json()["article"]


def _tags(client, headers=None):
    response = client.get("/api/tags", headers=headers or {})
    assert response.status_code == 200
    return response.json()


# 1.1: `tagCounts` alanı


def test_tag_counts_count_articles_of_every_author_per_tag(client, record_property):
    record_property("wi", "add-tag-counts#1.1")
    jake = _register(client)
    other = _register(client, "other")
    _create(client, jake, tags=["dragons", "training"])
    _create(client, jake, tags=["dragons"])
    _create(client, other, tags=["dragons", "angular"])
    _create(client, other)

    body = _tags(client)

    assert body == {
        "tags": ["dragons", "angular", "training"],
        "tagCounts": {"dragons": 3, "angular": 1, "training": 1},
    }


def test_tag_counts_count_an_article_once_for_a_repeated_tag(client, record_property):
    record_property("wi", "add-tag-counts#1.1")
    _create(client, _register(client), tags=["d", "d", "d"])

    assert _tags(client) == {"tags": ["d"], "tagCounts": {"d": 1}}


# 1.2: boş liste, taslaklar, zamanlanmış makaleler, güncelleme ve silme


def test_tag_counts_are_empty_without_articles(client, record_property):
    record_property("wi", "add-tag-counts#1.2")

    assert _tags(client) == {"tags": [], "tagCounts": {}}


def test_tag_counts_skip_drafts_even_for_their_author(client, record_property):
    record_property("wi", "add-tag-counts#1.2")
    headers = _register(client)
    _create(client, headers, tags=["t"])
    _create(client, headers, tags=["t", "d"], draft=True)

    assert _tags(client, headers) == {"tags": ["t"], "tagCounts": {"t": 1}}


def test_tag_counts_skip_articles_scheduled_for_later(client, record_property):
    record_property("wi", "add-tag-counts#1.2")
    headers = _register(client)
    _create(client, headers, tags=["t"])
    _create(client, headers, tags=["t", "later"], publishAt=FUTURE)

    assert _tags(client, headers) == {"tags": ["t"], "tagCounts": {"t": 1}}


def test_tag_counts_include_a_due_scheduled_article(client, session, record_property):
    record_property("wi", "add-tag-counts#1.2")
    headers = _register(client)
    _create(client, headers, tags=["t"])
    slug = _create(client, headers, tags=["t", "due"], publishAt=FUTURE)["slug"]
    # Yayın zamanı geçmişe alınır; test gerçek zamanı beklemez. Makaleyi ilk okuyan istek `/api/tags` olur.
    due = datetime(2002, 1, 1, tzinfo=timezone.utc)
    session.execute(update(Article).where(Article.slug == slug).values(publish_at=due))
    session.commit()

    assert _tags(client) == {"tags": ["t", "due"], "tagCounts": {"t": 2, "due": 1}}


def test_tag_counts_follow_article_update_and_delete(client, record_property):
    record_property("wi", "add-tag-counts#1.2")
    headers = _register(client)
    updated = _create(client, headers, tags=["kept", "old"])
    deleted = _create(client, headers, tags=["kept", "gone"])
    _create(client, headers, tags=["kept"])

    response = client.put(
        f"/api/articles/{updated['slug']}", headers=headers, json={"article": {"tagList": ["kept", "new"]}}
    )
    assert response.status_code == 200
    assert client.delete(f"/api/articles/{deleted['slug']}", headers=headers).status_code == 204

    assert _tags(client) == {"tags": ["kept", "new"], "tagCounts": {"kept": 2, "new": 1}}
