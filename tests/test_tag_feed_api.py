"""`GET /api/articles/feed`: takip edilen etiketlerin makaleleri."""
from datetime import UTC, datetime

from sqlalchemy import update

from conduit.models.article import Article

FUTURE = "2099-01-15T12:30:00Z"
# Zamanı gelmiş makalenin yayın zamanı.
DUE = datetime(2002, 1, 1, tzinfo=UTC)
EMPTY = {"articles": [], "articlesCount": 0}


def _register(client, username):
    user = {"username": username, "email": f"{username}@jake.jake", "password": "jakejake"}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _create(client, headers, title, tags=(), **fields):
    article = {"title": title, "description": "d", "body": "b", "tagList": list(tags), **fields}
    response = client.post("/api/articles", headers=headers, json={"article": article})
    assert response.status_code == 201
    return response.json()["article"]["slug"]


def _follow_tag(client, headers, tag):
    assert client.post(f"/api/tags/{tag}/follow", headers=headers).status_code == 200


def _feed(client, headers, **params):
    response = client.get("/api/articles/feed", headers=headers, params=params)
    assert response.status_code == 200
    return response.json()


def _titles(body):
    return [article["title"] for article in body["articles"]]


def test_feed_merges_followed_authors_and_tags_without_duplicates(client, record_property):
    record_property("wi", "add-tag-following#1.4")
    reader, x, y = (_register(client, name) for name in ("reader", "x", "y"))
    assert client.post("/api/profiles/x/follow", headers=reader).status_code == 200
    for tag in ("go", "rust"):
        _follow_tag(client, reader, tag)
    _create(client, x, "A")
    _create(client, y, "B", tags=["go"])
    _create(client, x, "C", tags=["go", "rust"])
    _create(client, y, "D", tags=["python"])
    _create(client, y, "E", tags=["rust", "go"])

    body = _feed(client, reader)

    assert _titles(body) == ["E", "C", "B", "A"]
    assert body["articlesCount"] == 4
    assert [article["author"]["following"] for article in body["articles"]] == [False, True, False, True]
    assert all("body" not in article for article in body["articles"])


def test_feed_paginates_tag_and_author_articles_together(client, record_property):
    record_property("wi", "add-tag-following#1.4")
    reader, x, y = (_register(client, name) for name in ("reader", "x", "y"))
    assert client.post("/api/profiles/x/follow", headers=reader).status_code == 200
    for tag in ("go", "rust"):
        _follow_tag(client, reader, tag)
    _create(client, x, "A", tags=["go"])
    _create(client, y, "B", tags=["go", "rust"])
    _create(client, x, "C")

    pages = [_feed(client, reader, limit=1, offset=offset) for offset in range(3)]

    assert [_titles(page) for page in pages] == [["C"], ["B"], ["A"]]
    assert [page["articlesCount"] for page in pages] == [3, 3, 3]


def test_tag_match_is_exact_and_case_sensitive(client, record_property):
    record_property("wi", "add-tag-following#1.4")
    reader, author = _register(client, "reader"), _register(client, "x")
    _follow_tag(client, reader, "go")
    _create(client, author, "A", tags=["Go"])
    _create(client, author, "B", tags=["golang"])
    _create(client, author, "C", tags=["g"])

    assert _feed(client, reader) == EMPTY


def test_feed_leaves_out_own_draft_and_deleted_articles(client, record_property):
    record_property("wi", "add-tag-following#1.4")
    reader, author = _register(client, "reader"), _register(client, "x")
    _follow_tag(client, reader, "go")
    _create(client, reader, "Kendi", tags=["go"])
    _create(client, author, "Taslak", tags=["go"], draft=True)
    _create(client, author, "Zamanlanmış", tags=["go"], publishAt=FUTURE)
    deleted = _create(client, author, "Silinmiş", tags=["go"])
    assert client.delete(f"/api/articles/{deleted}", headers=author).status_code == 204
    _create(client, author, "Görünen", tags=["go"])

    body = _feed(client, reader)

    assert _titles(body) == ["Görünen"]
    assert body["articlesCount"] == 1


def test_feed_leaves_out_blocked_users_until_unblocked(client, record_property):
    record_property("wi", "add-tag-following#1.4")
    reader, veli, ayse = (_register(client, name) for name in ("reader", "veli", "ayse"))
    _follow_tag(client, reader, "go")
    _create(client, veli, "Velinin", tags=["go"])
    _create(client, ayse, "Aysenin", tags=["go"])
    assert client.post("/api/profiles/veli/block", headers=reader).status_code == 200

    blocked = _feed(client, reader)

    assert _titles(blocked) == ["Aysenin"]
    assert blocked["articlesCount"] == 1
    assert client.delete("/api/profiles/veli/block", headers=reader).status_code == 200
    assert _titles(_feed(client, reader)) == ["Aysenin", "Velinin"]


def test_due_tagged_article_enters_the_feed(client, session, record_property):
    record_property("wi", "add-tag-following#1.4")
    reader, author = _register(client, "reader"), _register(client, "x")
    _follow_tag(client, reader, "go")
    slug = _create(client, author, "Zamanı gelen", tags=["go"], publishAt=FUTURE)
    session.execute(update(Article).where(Article.slug == slug).values(publish_at=DUE))
    session.commit()

    body = _feed(client, reader)

    assert _titles(body) == ["Zamanı gelen"]
    assert body["articlesCount"] == 1


def test_feed_drops_article_after_unfollow(client, record_property):
    record_property("wi", "add-tag-following#1.4")
    reader, author = _register(client, "reader"), _register(client, "x")
    _follow_tag(client, reader, "go")
    _create(client, author, "A", tags=["go"])
    assert _titles(_feed(client, reader)) == ["A"]

    assert client.delete("/api/tags/go/follow", headers=reader).status_code == 200

    assert _feed(client, reader) == EMPTY
