"""`GET`, `POST` ve `DELETE /api/articles/:slug/highlights[/:id]`."""
import pytest

NOT_FOUND = {"errors": {"article": ["not found"]}}
TOKEN_MISSING = {"errors": {"token": ["is missing"]}}
TOKEN_INVALID = {"errors": {"token": ["is invalid"]}}
BLANK = {"errors": {"text": ["can't be blank"]}}
INVALID = {"errors": {"text": ["is invalid"]}}
TOO_LONG = {"errors": {"text": ["is too long (maximum is 1000 characters)"]}}
BAD_OCCURRENCE = {"errors": {"occurrence": ["is invalid"]}}
LIMIT_REACHED = {"errors": {"highlights": ["limit reached"]}}
EMPTY = {"highlights": []}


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


def _url(slug, highlight_id=None):
    path = f"/api/articles/{slug}/highlights"
    return path if highlight_id is None else f"{path}/{highlight_id}"


def _body(text="Birinci cümle.", occurrence=0):
    return {"highlight": {"text": text, "occurrence": occurrence}}


def _post(client, slug, headers, text="Birinci cümle.", occurrence=0):
    return client.post(_url(slug), headers=headers, json=_body(text, occurrence))


def _save(client, slug, headers, text="Birinci cümle.", occurrence=0):
    """Yeni bir cümle saklar ve cevaptaki `highlight` nesnesini döner."""
    response = _post(client, slug, headers, text, occurrence)
    assert response.status_code == 201
    return response.json()["highlight"]


def _list(client, slug, headers):
    response = client.get(_url(slug), headers=headers)
    assert response.status_code == 200
    return response.json()["highlights"]


@pytest.fixture
def world(client):
    """Yazarın yayımlanmış bir makalesi ve okuyucu."""
    writer = _register(client, "writer")
    reader = _register(client)
    return {"writer": writer, "reader": reader, "slug": _create(client, writer)}


def test_post_stores_highlight_and_get_returns_it(client, world, record_property):
    record_property("wi", "add-article-highlights#1.2")
    slug, reader = world["slug"], world["reader"]
    assert _list(client, slug, reader) == []

    response = _post(client, slug, reader, "Birinci cümle.", 0)

    assert response.status_code == 201
    highlight = response.json()["highlight"]
    assert highlight["id"] is not None
    assert (highlight["text"], highlight["occurrence"]) == ("Birinci cümle.", 0)
    assert _list(client, slug, reader) == [highlight]


def test_list_is_in_saving_order(client, world, record_property):
    record_property("wi", "add-article-highlights#1.2")
    slug, reader = world["slug"], world["reader"]
    saved = [_save(client, slug, reader, text, occurrence) for text, occurrence in (("c", 5), ("a", 9), ("b", 1))]

    assert _list(client, slug, reader) == saved


def test_same_text_and_occurrence_is_not_stored_twice(client, world, record_property):
    record_property("wi", "add-article-highlights#1.2")
    slug, reader = world["slug"], world["reader"]
    first = _save(client, slug, reader)

    response = _post(client, slug, reader)

    assert response.status_code == 200
    assert response.json()["highlight"] == first
    assert _list(client, slug, reader) == [first]


def test_another_text_occurrence_article_or_user_is_a_new_highlight(client, world, record_property):
    record_property("wi", "add-article-highlights#1.2")
    slug, reader, writer = world["slug"], world["reader"], world["writer"]
    other_slug = _create(client, writer, "öteki makale")
    first = _save(client, slug, reader, "cümle", 0)

    second = _save(client, slug, reader, "cümle", 1)
    third = _save(client, slug, reader, "başka cümle", 0)
    _save(client, other_slug, reader, "cümle", 0)
    _save(client, slug, writer, "cümle", 0)

    assert _list(client, slug, reader) == [first, second, third]


@pytest.mark.parametrize(
    ("text", "occurrence"),
    [
        ("  baştaki ve sondaki boşluk \n\n", 0),
        ("<b>kalın</b>\n**yıldız**", 0),
        ("a" * 1000, 0),
        ("😀" * 1000, 0),
        ("cümle", 1000000),
    ],
    ids=["whitespace", "markup", "max-length", "max-length-code-points", "max-occurrence"],
)
def test_valid_highlight_is_stored_as_sent(client, world, record_property, text, occurrence):
    record_property("wi", "add-article-highlights#1.2")
    slug, reader = world["slug"], world["reader"]

    highlight = _save(client, slug, reader, text, occurrence)

    assert (highlight["text"], highlight["occurrence"]) == (text, occurrence)
    assert _list(client, slug, reader) == [highlight]


@pytest.mark.parametrize(
    ("request_args", "expected"),
    [
        ({}, BLANK),
        ({"json": {}}, BLANK),
        ({"json": {"highlight": {"occurrence": 0}}}, BLANK),
        ({"json": _body(None)}, BLANK),
        ({"json": _body("")}, BLANK),
        ({"json": _body("  \n\t ")}, BLANK),
        ({"json": _body(5)}, INVALID),
        ({"json": _body(True)}, INVALID),
        ({"json": _body(["cümle"])}, INVALID),
        ({"json": _body({"a": "b"})}, INVALID),
        ({"json": _body("a\x00b")}, INVALID),
        ({"json": _body("a" * 1001)}, TOO_LONG),
        ({"json": _body(occurrence=-1)}, BAD_OCCURRENCE),
        ({"json": _body(occurrence=1000001)}, BAD_OCCURRENCE),
        ({"json": _body(occurrence=10**30)}, BAD_OCCURRENCE),
        ({"json": _body(occurrence=1.5)}, BAD_OCCURRENCE),
        ({"json": _body(occurrence="0")}, BAD_OCCURRENCE),
        ({"json": _body(occurrence=True)}, BAD_OCCURRENCE),
    ],
    ids=[
        "no-body", "empty-object", "no-text", "null-text", "empty", "whitespace",
        "number", "bool", "list", "object", "nul", "too-long",
        "negative", "too-big", "huge", "float", "string-occurrence", "bool-occurrence",
    ],
)
def test_invalid_highlight_is_rejected_and_not_stored(client, world, record_property, request_args, expected):
    record_property("wi", "add-article-highlights#1.2")
    slug, reader = world["slug"], world["reader"]

    response = client.post(_url(slug), headers=reader, **request_args)

    assert response.status_code == 422
    assert response.json() == expected
    assert _list(client, slug, reader) == []


@pytest.mark.parametrize(
    "highlight", [{"text": "cümle"}, {"text": "cümle", "occurrence": None}], ids=["missing", "null"]
)
def test_occurrence_is_required(client, world, record_property, highlight):
    record_property("wi", "add-article-highlights#1.2")
    slug, reader = world["slug"], world["reader"]

    response = client.post(_url(slug), headers=reader, json={"highlight": highlight})

    assert response.status_code == 422
    assert set(response.json()["errors"]) == {"occurrence"}
    assert _list(client, slug, reader) == []


def test_at_most_100_highlights_per_user_and_article(client, world, record_property):
    record_property("wi", "add-article-highlights#1.2")
    slug, reader, writer = world["slug"], world["reader"], world["writer"]
    other_slug = _create(client, writer, "öteki makale")
    saved = [_save(client, slug, reader, f"cümle {number}") for number in range(100)]

    response = _post(client, slug, reader, "yüz birinci")

    assert response.status_code == 422
    assert response.json() == LIMIT_REACHED
    assert _list(client, slug, reader) == saved
    # Sınırdayken var olan cümlenin tekrarı yeni kayıt değildir.
    repeated = _post(client, slug, reader, "cümle 0")
    assert repeated.status_code == 200
    assert repeated.json()["highlight"] == saved[0]
    # Sınır kullanıcı ve makale başınadır.
    _save(client, other_slug, reader, "yüz birinci")
    _save(client, slug, writer, "yüz birinci")
    # Kaldırınca yer açılır.
    assert client.delete(_url(slug, saved[0]["id"]), headers=reader).status_code == 204
    _save(client, slug, reader, "yüz birinci")


def test_delete_removes_only_that_highlight_and_can_be_repeated(client, world, record_property):
    record_property("wi", "add-article-highlights#1.2")
    slug, reader = world["slug"], world["reader"]
    first = _save(client, slug, reader, "bir")
    second = _save(client, slug, reader, "iki")

    for _ in range(2):
        response = client.delete(_url(slug, first["id"]), headers=reader)

        assert response.status_code == 204
        assert response.content == b""
    assert _list(client, slug, reader) == [second]
    assert client.delete(_url(slug, second["id"]), headers=reader).status_code == 204
    assert client.get(_url(slug), headers=reader).json() == EMPTY


def test_highlight_belongs_to_its_owner_only(client, world, record_property):
    record_property("wi", "add-article-highlights#1.2")
    slug, reader, writer = world["slug"], world["reader"], world["writer"]
    highlight = _save(client, slug, reader, "okuyucunun cümlesi")

    assert client.get(_url(slug), headers=writer).json() == EMPTY
    assert "okuyucunun cümlesi" not in client.get(f"/api/articles/{slug}", headers=writer).text
    response = client.delete(_url(slug, highlight["id"]), headers=writer)

    assert response.status_code == 204
    assert _list(client, slug, reader) == [highlight]


@pytest.mark.parametrize("highlight_id", ["0", "2147483647", "99999999999999999999"])
def test_delete_of_unknown_number_is_204_and_removes_nothing(client, world, record_property, highlight_id):
    record_property("wi", "add-article-highlights#1.2")
    slug, reader = world["slug"], world["reader"]
    highlight = _save(client, slug, reader)

    response = client.delete(_url(slug, highlight_id), headers=reader)

    assert response.status_code == 204
    assert _list(client, slug, reader) == [highlight]


@pytest.mark.parametrize("highlight_id", ["abc", "-1", "1.5", "%00", "%C2%B2"])
def test_delete_of_non_number_gives_no_server_error(client, world, record_property, highlight_id):
    record_property("wi", "add-article-highlights#1.2")
    slug, reader = world["slug"], world["reader"]
    highlight = _save(client, slug, reader)

    response = client.delete(_url(slug, highlight_id), headers=reader)

    assert response.status_code < 500
    assert _list(client, slug, reader) == [highlight]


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
@pytest.mark.parametrize("method", ["GET", "POST", "DELETE"])
def test_identity_is_checked_first(client, world, record_property, headers, expected, exists, method):
    record_property("wi", "add-article-highlights#1.2")
    slug = world["slug"] if exists else "no-such-article"
    url = _url(slug, 1) if method == "DELETE" else _url(slug)
    body = {"json": _body(5)} if method == "POST" else {}

    response = client.request(method, url, headers=headers, **body)

    assert response.status_code == 401
    assert response.json() == expected


@pytest.mark.parametrize("target", ["missing", "nul", "own-draft", "other-draft", "deleted"])
@pytest.mark.parametrize(
    ("method", "highlight_id", "request_args"),
    [
        ("GET", None, {}),
        ("POST", None, {"json": _body()}),
        ("POST", None, {"json": _body(5)}),
        ("DELETE", 1, {}),
    ],
    ids=["get", "post", "post-invalid", "delete"],
)
def test_article_must_be_published_and_is_checked_before_fields(
    client, world, record_property, target, method, highlight_id, request_args
):
    record_property("wi", "add-article-highlights#1.2")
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

    response = client.request(method, _url(slug, highlight_id), headers=reader, **request_args)

    assert response.status_code == 404
    assert response.json() == NOT_FOUND


def test_highlight_stays_when_article_title_and_body_change(client, world, record_property):
    record_property("wi", "add-article-highlights#1.2")
    slug, reader, writer = world["slug"], world["reader"], world["writer"]
    highlight = _save(client, slug, reader, "b")

    changed = {"article": {"title": "yeni başlık", "body": "bambaşka"}}
    response = client.put(f"/api/articles/{slug}", headers=writer, json=changed)

    assert response.status_code == 200
    assert _list(client, response.json()["article"]["slug"], reader) == [highlight]


def test_restored_article_keeps_the_highlight(client, world, record_property):
    record_property("wi", "add-article-highlights#1.2")
    slug, reader, writer = world["slug"], world["reader"], world["writer"]
    highlight = _save(client, slug, reader)
    assert client.delete(f"/api/articles/{slug}", headers=writer).status_code == 204
    assert client.get(_url(slug), headers=reader).status_code == 404

    assert client.post(f"/api/user/deleted-articles/{slug}/restore", headers=writer).status_code == 200

    assert _list(client, slug, reader) == [highlight]
