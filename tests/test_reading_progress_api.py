"""`PUT /api/articles/:slug/progress`."""
import pytest
from sqlalchemy import func, select

NOT_FOUND = {"errors": {"article": ["not found"]}}
BLANK = {"errors": {"progress": ["can't be blank"]}}
INVALID = {"errors": {"progress": ["is invalid"]}}
TOKEN_MISSING = {"errors": {"token": ["is missing"]}}
TOKEN_INVALID = {"errors": {"token": ["is invalid"]}}


def _register(client, username="jake"):
    """Kullanıcıyı kaydeder ve `Authorization` header'ını döner."""
    user = {"username": username, "email": f"{username}@jake.jake", "password": "jakejake"}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _create(client, headers, title="makale", **fields):
    article = {"title": title, "description": "d", "body": "b", **fields}
    response = client.post("/api/articles", headers=headers, json={"article": article})
    assert response.status_code == 201
    return response.json()["article"]


def _put(client, slug, headers, **request_args):
    return client.put(f"/api/articles/{slug}/progress", headers=headers, **request_args)


def _read(client, slug, headers):
    response = client.get(f"/api/articles/{slug}", headers=headers)
    assert response.status_code == 200
    return response.json()["article"]


def _rows(connection):
    from conduit.models.reading_progress import ReadingProgress

    return connection.execute(select(func.count()).select_from(ReadingProgress)).scalar_one()


@pytest.fixture
def reading(client):
    """Yazarın yayımlanmış bir makalesi ve okuyucu."""
    writer = _register(client, "writer")
    reader = _register(client)
    return reader, _create(client, writer)


@pytest.mark.parametrize("value", [1, 40, 100])
def test_put_progress_stores_value_and_returns_empty_204(client, reading, record_property, value):
    record_property("wi", "add-reading-progress#1.2")
    reader, article = reading

    response = _put(client, article["slug"], reader, json={"progress": value})

    assert response.status_code == 204
    assert response.content == b""
    after = _read(client, article["slug"], reader)
    assert after["readingProgress"] == value
    assert after["updatedAt"] == article["updatedAt"]


def test_progress_only_grows(client, connection, reading, record_property):
    record_property("wi", "add-reading-progress#1.2")
    reader, article = reading
    slug = article["slug"]
    seen = []

    for value in (60, 20, 60, 0, 80):
        assert _put(client, slug, reader, json={"progress": value}).status_code == 204
        seen.append(_read(client, slug, reader)["readingProgress"])

    assert seen == [60, 60, 60, 60, 80]
    assert _rows(connection) == 1


def test_zero_progress_adds_no_row(client, connection, reading, record_property):
    record_property("wi", "add-reading-progress#1.2")
    reader, article = reading

    response = _put(client, article["slug"], reader, json={"progress": 0})

    assert response.status_code == 204
    assert _rows(connection) == 0


@pytest.mark.parametrize(
    "request_args",
    [{}, {"json": {}}, {"json": {"progress": None}}],
    ids=["no-body", "missing", "null"],
)
def test_missing_progress_is_blank(client, connection, reading, record_property, request_args):
    record_property("wi", "add-reading-progress#1.2")
    reader, article = reading

    response = _put(client, article["slug"], reader, **request_args)

    assert response.status_code == 422
    assert response.json() == BLANK
    assert _rows(connection) == 0


@pytest.mark.parametrize(
    "value",
    [101, -1, 10**30, 40.5, "40", "", True, False, [40], {"value": 40}],
    ids=["over", "negative", "huge", "float", "string", "empty-string", "true", "false", "list", "object"],
)
def test_invalid_progress_is_rejected_and_not_stored(client, reading, record_property, value):
    record_property("wi", "add-reading-progress#1.2")
    reader, article = reading
    assert _put(client, article["slug"], reader, json={"progress": 10}).status_code == 204

    response = _put(client, article["slug"], reader, json={"progress": value})

    assert response.status_code == 422
    assert response.json() == INVALID
    assert _read(client, article["slug"], reader)["readingProgress"] == 10


@pytest.mark.parametrize(
    ("headers", "expected"),
    [
        ({}, TOKEN_MISSING),
        ({"Authorization": "Bearer abc"}, TOKEN_MISSING),
        ({"Authorization": "Token abc.def.ghi"}, TOKEN_INVALID),
    ],
    ids=["no-header", "other-scheme", "bad-token"],
)
@pytest.mark.parametrize("exists", [True, False], ids=["existing", "missing-article"])
def test_identity_is_checked_first(client, reading, record_property, headers, expected, exists):
    record_property("wi", "add-reading-progress#1.2")
    _, article = reading
    slug = article["slug"] if exists else "no-such-article"

    response = _put(client, slug, headers, json={"progress": "bad"})

    assert response.status_code == 401
    assert response.json() == expected


@pytest.mark.parametrize("target", ["missing", "nul", "own-draft", "other-draft"])
@pytest.mark.parametrize("value", [40, "bad"], ids=["valid-value", "invalid-value"])
def test_article_is_checked_before_progress(client, record_property, target, value):
    record_property("wi", "add-reading-progress#1.2")
    reader = _register(client)
    writer = _register(client, "writer")
    slugs = {
        "missing": "no-such-article",
        "nul": "no%00such",
        "own-draft": _create(client, reader, "kendi taslağım", draft=True)["slug"],
        "other-draft": _create(client, writer, "yazarın taslağı", draft=True)["slug"],
    }

    response = _put(client, slugs[target], reader, json={"progress": value})

    assert response.status_code == 404
    assert response.json() == NOT_FOUND
