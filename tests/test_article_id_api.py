"""Tek makale cevaplarındaki değişmeyen `article.id` alanı."""
from datetime import datetime, timezone

from sqlalchemy import update

from conduit.models.article import Article

VALID = {"title": "Ejderha", "description": "d", "body": "b"}
FUTURE = "2099-01-15T12:30:00Z"


def _register(client, username="jake"):
    """Kullanıcıyı kaydeder ve `Authorization` header'ını döner."""
    user = {"username": username, "email": f"{username}@jake.jake", "password": "jakejake"}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _article(response, status=200):
    assert response.status_code == status, response.text
    return response.json()["article"]


def _create(client, headers, **changes):
    response = client.post("/api/articles", headers=headers, json={"article": {**VALID, **changes}})
    return _article(response, 201)


def _read(client, slug, headers=None):
    return _article(client.get(f"/api/articles/{slug}", headers=headers or {}))


def _put(client, headers, slug, **article):
    return _article(client.put(f"/api/articles/{slug}", headers=headers, json={"article": article}))


# 1.1: tek makale cevapları `id` verir, ötekiler değişmez


def test_every_single_article_response_carries_the_id(client, record_property):
    record_property("wi", "keep-draft-copy-after-publish#1.1")
    author, reader = _register(client), _register(client, "reader")
    created = _create(client, author)
    slug = created["slug"]
    path = f"/api/articles/{slug}"

    assert type(created.get("id")) is int
    responses = [_read(client, slug), _put(client, author, slug, body="yeni")]
    for suffix, headers in [("/favorite", reader), ("/read-later", reader), ("/pin", author), ("/comment-lock", author)]:
        responses.append(_article(client.post(path + suffix, headers=headers)))
        responses.append(_article(client.delete(path + suffix, headers=headers)))
    versions = client.get(f"{path}/versions", headers=author).json()["versions"]
    responses.append(_article(client.post(f"{path}/versions/{versions[0]['id']}/restore", headers=author)))
    assert client.delete(path, headers=author).status_code == 204
    responses.append(_article(client.post(f"/api/user/deleted-articles/{slug}/restore", headers=author)))

    assert [article.get("id") for article in responses] == [created["id"]] * len(responses)


def test_lists_shared_draft_and_export_do_not_carry_the_article_id(client, record_property):
    record_property("wi", "keep-draft-copy-after-publish#1.1")
    author, reader = _register(client), _register(client, "reader")
    assert client.post("/api/profiles/jake/follow", headers=reader).status_code == 200
    published = _create(client, author)
    draft = _create(client, author, title="Taslak", draft=True)
    link = client.post(f"/api/articles/{draft['slug']}/share-link", headers=author)
    assert link.status_code == 200

    shared = _article(client.get(f"/api/draft-links/{link.json()['shareLink']['token']}"))
    listed = [
        client.get("/api/articles?author=jake").json()["articles"],
        client.get("/api/articles/feed", headers=reader).json()["articles"],
        client.get("/api/articles/drafts", headers=author).json()["articles"],
    ]
    exported = client.get("/api/user/export", headers=author).json()["articles"]

    assert type(published.get("id")) is int
    assert [len(items) for items in listed] == [1, 1, 1]
    assert all("id" not in item for items in listed for item in items)
    assert "id" not in shared
    assert len(exported) == 2
    assert all("id" not in item for item in exported)


# 1.2: kimlik makaleye özgüdür ve değişmez


def test_each_article_has_its_own_id(client, record_property):
    record_property("wi", "keep-draft-copy-after-publish#1.2")
    headers = _register(client)

    first, second = _create(client, headers), _create(client, headers)

    assert type(first.get("id")) is int
    assert type(second.get("id")) is int
    assert first["id"] != second["id"]
    assert _read(client, first["slug"])["id"] == first["id"]
    assert _read(client, second["slug"])["id"] == second["id"]


def test_id_survives_manual_publishing_and_title_changes(client, record_property):
    record_property("wi", "keep-draft-copy-after-publish#1.2")
    headers = _register(client)
    draft = _create(client, headers, draft=True)

    published = _put(client, headers, draft["slug"], title="Yayımlanan", draft=False)
    renamed = _put(client, headers, published["slug"], title="Yeniden adlandırılan")

    assert published["createdAt"] != draft["createdAt"]
    assert len({draft["slug"], published["slug"], renamed["slug"]}) == 3
    assert type(draft.get("id")) is int
    assert published.get("id") == draft["id"]
    assert renamed.get("id") == draft["id"]
    assert _read(client, renamed["slug"])["id"] == draft["id"]


def test_id_survives_scheduled_publishing(client, session, record_property):
    record_property("wi", "keep-draft-copy-after-publish#1.2")
    headers = _register(client)
    scheduled = _create(client, headers, publishAt=FUTURE)
    # Zamanlanmış makalenin yayın zamanı geçmişe alınır; test gerçek zamanı beklemez.
    due = datetime(2002, 1, 1, tzinfo=timezone.utc)
    session.execute(update(Article).where(Article.slug == scheduled["slug"]).values(publish_at=due))
    session.commit()

    published = _read(client, scheduled["slug"])

    assert published["draft"] is False
    assert published["createdAt"] != scheduled["createdAt"]
    assert type(scheduled.get("id")) is int
    assert published.get("id") == scheduled["id"]
