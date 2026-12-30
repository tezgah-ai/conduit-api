"""`GET /api/articles/feed` endpoint'i."""
import pytest

INVALID = ["is invalid"]


def _register(client, username):
    """Kullanıcıyı kaydeder ve `Authorization` header'ını döner."""
    user = {"username": username, "email": f"{username}@jake.jake", "password": "jakejake"}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _create(client, headers, title, tags=()):
    article = {"title": title, "description": "Açıklama", "body": "Gövde", "tagList": list(tags)}
    response = client.post("/api/articles", headers=headers, json={"article": article})
    assert response.status_code == 201
    return response.json()["article"]


def _follow(client, headers, username):
    assert client.post(f"/api/profiles/{username}/follow", headers=headers).status_code == 200


def _feed(client, headers, **params):
    response = client.get("/api/articles/feed", headers=headers, params=params)
    assert response.status_code == 200
    return response.json()


def test_feed_items_match_single_article_without_body(client, record_property):
    record_property("wi", "add-personal-feed#1.2")
    reader, author = _register(client, "feed-reader"), _register(client, "feed-x")
    _follow(client, reader, "feed-x")
    slug = _create(client, author, "Akış makalesi", tags=["training", "dragons"])["slug"]
    assert client.post(f"/api/articles/{slug}/favorite", headers=reader).status_code == 200
    single = client.get(f"/api/articles/{slug}", headers=reader).json()["article"]

    body = _feed(client, reader)

    expected = {key: value for key, value in single.items() if key not in ("body", "sources", "id")}
    assert body == {"articles": [expected], "articlesCount": 1}
    assert body["articles"][0]["author"]["following"] is True
    assert body["articles"][0]["favorited"] is True
    assert body["articles"][0]["favoritesCount"] == 1


def test_feed_applies_limit_and_offset(client, record_property):
    record_property("wi", "add-personal-feed#1.2")
    reader, author = _register(client, "feed-reader"), _register(client, "feed-x")
    _follow(client, reader, "feed-x")
    for title in ["A", "B", "C"]:
        _create(client, author, title)

    body = _feed(client, reader, limit=1, offset=1)

    assert [article["title"] for article in body["articles"]] == ["B"]
    assert body["articlesCount"] == 3


@pytest.mark.parametrize("field", ["limit", "offset"])
@pytest.mark.parametrize("value", ["-1", "abc", "1.5"])
def test_feed_rejects_invalid_pagination_value(client, record_property, field, value):
    record_property("wi", "add-personal-feed#1.2")
    reader = _register(client, "feed-reader")

    response = client.get("/api/articles/feed", headers=reader, params={field: value})

    assert response.status_code == 422
    assert response.json() == {"errors": {field: INVALID}}


def test_feed_reports_all_invalid_pagination_values(client, record_property):
    record_property("wi", "add-personal-feed#1.2")
    reader = _register(client, "feed-reader")

    response = client.get("/api/articles/feed", headers=reader, params={"limit": "-1", "offset": "abc"})

    assert response.status_code == 422
    assert response.json() == {"errors": {"limit": INVALID, "offset": INVALID}}


@pytest.mark.parametrize("params", [{}, {"limit": "abc"}], ids=["no-params", "invalid-limit"])
@pytest.mark.parametrize(
    ("headers", "error"),
    [({}, "is missing"), ({"Authorization": "Token abc.def.ghi"}, "is invalid")],
    ids=["anonymous", "bad-token"],
)
def test_feed_requires_valid_token_before_validating_params(client, record_property, headers, error, params):
    record_property("wi", "add-personal-feed#1.2")

    response = client.get("/api/articles/feed", headers=headers, params=params)

    assert response.status_code == 401
    assert response.json() == {"errors": {"token": [error]}}
