"""`GET`, `PUT` ve `DELETE /api/articles/:slug/note`."""
import pytest

NOT_FOUND = {"errors": {"article": ["not found"]}}
BLANK = {"errors": {"body": ["can't be blank"]}}
INVALID = {"errors": {"body": ["is invalid"]}}
TOO_LONG = {"errors": {"body": ["is too long (maximum is 5000 characters)"]}}
TOKEN_MISSING = {"errors": {"token": ["is missing"]}}
TOKEN_INVALID = {"errors": {"token": ["is invalid"]}}
EMPTY = {"note": None}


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
    return response.json()["article"]["slug"]


def _url(slug):
    return f"/api/articles/{slug}/note"


def _note(body):
    return {"note": {"body": body}}


def _put(client, slug, headers, body):
    return client.put(_url(slug), headers=headers, json=_note(body))


def _get(client, slug, headers):
    response = client.get(_url(slug), headers=headers)
    assert response.status_code == 200
    return response.json()


@pytest.fixture
def world(client):
    """Yazarın yayımlanmış bir makalesi ve okuyucu."""
    writer = _register(client, "writer")
    reader = _register(client)
    return {"writer": writer, "reader": reader, "slug": _create(client, writer)}


def test_put_stores_note_and_get_returns_it(client, world, record_property):
    record_property("wi", "add-article-notes#1.2")
    slug, reader = world["slug"], world["reader"]
    assert _get(client, slug, reader) == EMPTY

    response = _put(client, slug, reader, "ilk not")

    assert response.status_code == 200
    assert response.json() == _note("ilk not")
    assert _get(client, slug, reader) == _note("ilk not")


def test_second_put_replaces_the_note(client, world, record_property):
    record_property("wi", "add-article-notes#1.2")
    slug, reader = world["slug"], world["reader"]
    assert _put(client, slug, reader, "ilk not").status_code == 200

    response = _put(client, slug, reader, "yeni not")

    assert response.status_code == 200
    assert response.json() == _note("yeni not")
    assert _get(client, slug, reader) == _note("yeni not")


def test_delete_removes_note_and_can_be_repeated(client, world, record_property):
    record_property("wi", "add-article-notes#1.2")
    slug, reader = world["slug"], world["reader"]
    assert _put(client, slug, reader, "ilk not").status_code == 200

    for _ in range(2):
        response = client.delete(_url(slug), headers=reader)

        assert response.status_code == 204
        assert response.content == b""
    assert _get(client, slug, reader) == EMPTY


def test_note_belongs_to_one_user_and_one_article(client, world, record_property):
    record_property("wi", "add-article-notes#1.2")
    slug, reader, writer = world["slug"], world["reader"], world["writer"]
    other_slug = _create(client, writer, "öteki makale")
    assert _put(client, slug, reader, "okuyucunun notu").status_code == 200

    assert _get(client, slug, writer) == EMPTY
    assert _get(client, other_slug, reader) == EMPTY
    assert "okuyucunun notu" not in client.get(f"/api/articles/{slug}", headers=writer).text

    assert _put(client, slug, writer, "yazarın notu").status_code == 200
    assert _put(client, other_slug, reader, "öteki not").status_code == 200
    assert client.delete(_url(slug), headers=writer).status_code == 204

    assert _get(client, slug, reader) == _note("okuyucunun notu")
    assert _get(client, other_slug, reader) == _note("öteki not")


@pytest.mark.parametrize(
    "text",
    ["  baştaki ve sondaki boşluk \n\n", "<b>kalın</b>\n**yıldız**", "a" * 5000, "😀" * 5000],
    ids=["whitespace", "markup", "max-length", "max-length-code-points"],
)
def test_valid_text_is_stored_as_sent(client, world, record_property, text):
    record_property("wi", "add-article-notes#1.2")
    slug, reader = world["slug"], world["reader"]

    response = _put(client, slug, reader, text)

    assert response.status_code == 200
    assert response.json() == _note(text)
    assert _get(client, slug, reader) == _note(text)


@pytest.mark.parametrize(
    ("request_args", "expected"),
    [
        ({}, BLANK),
        ({"json": {}}, BLANK),
        ({"json": {"note": {}}}, BLANK),
        ({"json": _note("")}, BLANK),
        ({"json": _note("  \n\t ")}, BLANK),
        ({"json": _note(5)}, INVALID),
        ({"json": _note(True)}, INVALID),
        ({"json": _note(["not"])}, INVALID),
        ({"json": _note({"text": "not"})}, INVALID),
        ({"json": _note("a\x00b")}, INVALID),
        ({"json": _note("a" * 5001)}, TOO_LONG),
    ],
    ids=[
        "no-body", "empty-object", "no-text", "empty", "whitespace",
        "number", "bool", "list", "object", "nul", "too-long",
    ],
)
def test_invalid_text_is_rejected_and_note_is_kept(client, world, record_property, request_args, expected):
    record_property("wi", "add-article-notes#1.2")
    slug, reader = world["slug"], world["reader"]
    assert _put(client, slug, reader, "ilk not").status_code == 200

    response = client.put(_url(slug), headers=reader, **request_args)

    assert response.status_code == 422
    assert response.json() == expected
    assert _get(client, slug, reader) == _note("ilk not")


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
@pytest.mark.parametrize("method", ["GET", "PUT", "DELETE"])
def test_identity_is_checked_first(client, world, record_property, headers, expected, exists, method):
    record_property("wi", "add-article-notes#1.2")
    slug = world["slug"] if exists else "no-such-article"
    body = {"json": _note(5)} if method == "PUT" else {}

    response = client.request(method, _url(slug), headers=headers, **body)

    assert response.status_code == 401
    assert response.json() == expected


@pytest.mark.parametrize("target", ["missing", "nul", "own-draft", "other-draft", "deleted"])
@pytest.mark.parametrize(
    ("method", "request_args"),
    [("GET", {}), ("PUT", {"json": _note("not")}), ("PUT", {"json": _note(5)}), ("DELETE", {})],
    ids=["get", "put", "put-invalid", "delete"],
)
def test_article_must_be_published_and_is_checked_before_text(
    client, world, record_property, target, method, request_args
):
    record_property("wi", "add-article-notes#1.2")
    reader, writer = world["reader"], world["writer"]
    if target == "missing":
        slug = "no-such-article"
    elif target == "nul":
        slug = "no%00such"
    elif target == "own-draft":
        slug = _create(client, reader, "kendi taslağım", draft=True)
    elif target == "other-draft":
        slug = _create(client, writer, "yazarın taslağı", draft=True)
    else:
        slug = world["slug"]
        assert client.delete(f"/api/articles/{slug}", headers=writer).status_code == 204

    response = client.request(method, _url(slug), headers=reader, **request_args)

    assert response.status_code == 404
    assert response.json() == NOT_FOUND


def test_restored_article_keeps_the_note(client, world, record_property):
    record_property("wi", "add-article-notes#1.2")
    slug, reader, writer = world["slug"], world["reader"], world["writer"]
    assert _put(client, slug, reader, "ilk not").status_code == 200
    assert client.delete(f"/api/articles/{slug}", headers=writer).status_code == 204
    assert client.get(_url(slug), headers=reader).status_code == 404

    assert client.post(f"/api/user/deleted-articles/{slug}/restore", headers=writer).status_code == 200

    assert _get(client, slug, reader) == _note("ilk not")


def test_note_is_not_filtered_and_creates_no_notification(client, world, record_property):
    record_property("wi", "add-article-notes#1.2")
    slug, reader, writer = world["slug"], world["reader"], world["writer"]
    text = "siktir, bunu @writer görmeli"

    response = _put(client, slug, reader, text)

    assert response.status_code == 200
    assert response.json() == _note(text)
    notifications = client.get("/api/notifications", headers=writer)
    assert notifications.status_code == 200
    assert notifications.json()["notifications"] == []
