"""Okuma kaydı ve okuyucu sayısı: `POST`/`GET /api/articles/{slug}/reads`."""
import pytest

ARTICLE_NOT_FOUND = {"errors": {"article": ["not found"]}}
FORBIDDEN = {"errors": {"article": ["forbidden"]}}
TOKEN_MISSING = {"errors": {"token": ["is missing"]}}
TOKEN_INVALID = {"errors": {"token": ["is invalid"]}}
BAD_TOKEN = {"Authorization": "Token not-a-jwt"}
BLANK = "can't be blank"
INVALID = "is invalid"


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


def _published(client):
    """Yazarın header'ı ve yayımlanmış makalesinin `slug`'ı."""
    writer = _register(client, "writer")
    return writer, _create(client, writer)


def _read(client, slug, headers=None, reader_id=None):
    """Okumayı bildirir; `reader_id` verilmezse gövde gönderilmez."""
    body = {} if reader_id is None else {"json": {"readerId": reader_id}}
    return client.post(f"/api/articles/{slug}/reads", headers=headers or {}, **body)


def _assert_recorded(response):
    assert response.status_code == 204
    assert response.content == b""


def _count(client, slug, headers):
    response = client.get(f"/api/articles/{slug}/reads", headers=headers)
    assert response.status_code == 200
    return response.json()


# 1.2: okumanın kaydedilmesi


def test_user_is_counted_once_whatever_reader_id_is_sent(client, record_property):
    record_property("wi", "add-read-count#1.2")
    writer, slug = _published(client)
    reader = _register(client)

    _assert_recorded(_read(client, slug, reader))
    _assert_recorded(_read(client, slug, reader))
    _assert_recorded(_read(client, slug, reader, "browser-1"))
    _assert_recorded(_read(client, slug, reader, "browser-2"))

    assert _count(client, slug, writer) == {"readCount": 1}


def test_different_users_and_reader_ids_are_counted_separately(client, record_property):
    record_property("wi", "add-read-count#1.2")
    writer, slug = _published(client)

    _assert_recorded(_read(client, slug, _register(client, "first")))
    _assert_recorded(_read(client, slug, _register(client, "second")))
    for reader_id in ("browser-1", "browser-2", "browser-1"):
        _assert_recorded(_read(client, slug, reader_id=reader_id))

    assert _count(client, slug, writer) == {"readCount": 4}


def test_same_reader_is_counted_in_each_article(client, record_property):
    record_property("wi", "add-read-count#1.2")
    writer, first = _published(client)
    second = _create(client, writer, "öteki makale")
    reader = _register(client)

    for slug in (first, second):
        _assert_recorded(_read(client, slug, reader))
        _assert_recorded(_read(client, slug, reader_id="browser-1"))

    assert _count(client, first, writer) == {"readCount": 2}
    assert _count(client, second, writer) == {"readCount": 2}


@pytest.mark.parametrize("reader_id", [None, "browser-1"], ids=["no-body", "reader-id"])
def test_author_is_not_counted(client, record_property, reader_id):
    record_property("wi", "add-read-count#1.2")
    writer, slug = _published(client)

    _assert_recorded(_read(client, slug, writer, reader_id))

    assert _count(client, slug, writer) == {"readCount": 0}


def test_reader_id_of_64_characters_is_accepted(client, record_property):
    record_property("wi", "add-read-count#1.2")
    writer, slug = _published(client)

    _assert_recorded(_read(client, slug, reader_id="a" * 64))

    assert _count(client, slug, writer) == {"readCount": 1}


def test_invalid_token_falls_back_to_reader_id(client, record_property):
    record_property("wi", "add-read-count#1.2")
    writer, slug = _published(client)

    _assert_recorded(_read(client, slug, BAD_TOKEN, "browser-1"))
    _assert_recorded(_read(client, slug, reader_id="browser-1"))

    assert _count(client, slug, writer) == {"readCount": 1}


def test_invalid_token_without_reader_id_is_rejected(client, record_property):
    record_property("wi", "add-read-count#1.2")
    writer, slug = _published(client)

    response = _read(client, slug, BAD_TOKEN)

    assert response.status_code == 422
    assert response.json() == {"errors": {"readerId": [BLANK]}}
    assert _count(client, slug, writer) == {"readCount": 0}


@pytest.mark.parametrize("reader_id", [None, "browser-1"], ids=["no-body", "reader-id"])
@pytest.mark.parametrize("target", ["missing", "draft"])
def test_read_of_unreadable_article_is_not_found(client, record_property, target, reader_id):
    record_property("wi", "add-read-count#1.2")
    writer = _register(client, "writer")
    slug = _create(client, writer, draft=True) if target == "draft" else "no-such-article"

    for headers in ({}, writer, _register(client)):
        response = _read(client, slug, headers, reader_id)

        assert response.status_code == 404
        assert response.json() == ARTICLE_NOT_FOUND


def test_reads_do_not_change_article_response(client, record_property):
    record_property("wi", "add-read-count#1.2")
    writer, slug = _published(client)
    before = client.get(f"/api/articles/{slug}", headers=writer).json()

    _assert_recorded(_read(client, slug, _register(client)))
    _assert_recorded(_read(client, slug, reader_id="browser-1"))

    assert client.get(f"/api/articles/{slug}", headers=writer).json() == before
    assert _count(client, slug, writer) == {"readCount": 2}


def test_getting_the_article_is_not_a_read(client, record_property):
    record_property("wi", "add-read-count#1.2")
    writer, slug = _published(client)

    assert client.get(f"/api/articles/{slug}", headers=_register(client)).status_code == 200
    assert client.get(f"/api/articles/{slug}").status_code == 200

    assert _count(client, slug, writer) == {"readCount": 0}


# 1.3: okuyucu sayısı


def test_author_gets_zero_for_unread_article(client, record_property):
    record_property("wi", "add-read-count#1.3")
    writer, slug = _published(client)

    assert _count(client, slug, writer) == {"readCount": 0}


@pytest.mark.parametrize("target", ["published", "draft", "missing"])
@pytest.mark.parametrize(
    ("headers", "expected"), [({}, TOKEN_MISSING), (BAD_TOKEN, TOKEN_INVALID)], ids=["no-token", "bad-token"]
)
def test_count_checks_identity_first(client, record_property, target, headers, expected):
    record_property("wi", "add-read-count#1.3")
    writer = _register(client, "writer")
    slug = "no-such-article" if target == "missing" else _create(client, writer, draft=target == "draft")

    response = client.get(f"/api/articles/{slug}/reads", headers=headers)

    assert response.status_code == 401
    assert response.json() == expected


@pytest.mark.parametrize("requester", ["writer", "reader"])
@pytest.mark.parametrize("target", ["draft", "missing"])
def test_count_of_unreadable_article_is_not_found(client, record_property, target, requester):
    record_property("wi", "add-read-count#1.3")
    headers = {"writer": _register(client, "writer"), "reader": _register(client)}
    slug = _create(client, headers["writer"], draft=True) if target == "draft" else "no-such-article"

    response = client.get(f"/api/articles/{slug}/reads", headers=headers[requester])

    assert response.status_code == 404
    assert response.json() == ARTICLE_NOT_FOUND


def test_count_is_forbidden_to_other_users(client, record_property):
    record_property("wi", "add-read-count#1.3")
    _, slug = _published(client)
    reader = _register(client)
    _assert_recorded(_read(client, slug, reader))

    response = client.get(f"/api/articles/{slug}/reads", headers=reader)

    assert response.status_code == 403
    assert response.json() == FORBIDDEN


# 1.4: ayrıştırılamayan ve hatalı gövde, eski `slug`, silinen hesap


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (b"", BLANK),
        (b"{}", BLANK),
        (b"null", BLANK),
        (b'["browser-1"]', BLANK),
        (b'"browser-1"', BLANK),
        (b'{"readerId": null}', BLANK),
        (b'{"readerId": ""}', BLANK),
        (b'{"readerId": "   "}', BLANK),
        (b'{"readerId": "\\t\\n"}', BLANK),
        (b'{"readerId": 5}', INVALID),
        (b'{"readerId": 0}', INVALID),
        (b'{"readerId": false}', INVALID),
        (b'{"readerId": []}', INVALID),
        (b'{"readerId": {}}', INVALID),
        (b'{"readerId": "a\\u0000b"}', INVALID),
        (b'{"readerId": "\\ud800"}', INVALID),
        (b'{"readerId": "' + b"a" * 65 + b'"}', INVALID),
    ],
    ids=[
        "no-payload",
        "missing",
        "null-body",
        "list-body",
        "string-body",
        "null",
        "empty",
        "spaces",
        "tab-newline",
        "number",
        "zero",
        "false",
        "list",
        "object",
        "nul",
        "surrogate",
        "too-long",
    ],
)
def test_invalid_reader_id_is_rejected_and_not_counted(client, record_property, content, message):
    record_property("wi", "add-read-count#1.4")
    writer, slug = _published(client)

    response = client.post(
        f"/api/articles/{slug}/reads", headers={"Content-Type": "application/json"}, content=content
    )

    assert response.status_code == 422
    assert response.json() == {"errors": {"readerId": [message]}}
    assert _count(client, slug, writer) == {"readCount": 0}


@pytest.mark.parametrize("content", [b"{", b"browser-1"], ids=["truncated", "plain-text"])
def test_unparseable_body_is_rejected_and_not_counted(client, record_property, content):
    record_property("wi", "add-read-count#1.4")
    writer, slug = _published(client)

    response = client.post(
        f"/api/articles/{slug}/reads", headers={"Content-Type": "application/json"}, content=content
    )

    assert response.status_code == 422
    assert _count(client, slug, writer) == {"readCount": 0}


def test_old_slug_reads_and_counts_the_same_article(client, record_property):
    record_property("wi", "add-read-count#1.4")
    writer = _register(client, "writer")
    old = _create(client, writer, "eski başlık")
    reader = _register(client)
    _assert_recorded(_read(client, old, reader))
    response = client.put(f"/api/articles/{old}", headers=writer, json={"article": {"title": "yeni başlık"}})
    assert response.status_code == 200
    new = response.json()["article"]["slug"]
    assert new != old

    _assert_recorded(_read(client, old, reader))
    _assert_recorded(_read(client, new, reader))
    _assert_recorded(_read(client, old, reader_id="browser-1"))

    assert _count(client, old, writer) == {"readCount": 2}
    assert _count(client, new, writer) == {"readCount": 2}


def test_deleting_reader_account_lowers_the_count(client, record_property):
    record_property("wi", "add-read-count#1.4")
    writer, slug = _published(client)
    leaving = _register(client, "leaving")
    _assert_recorded(_read(client, slug, leaving))
    _assert_recorded(_read(client, slug, _register(client)))
    _assert_recorded(_read(client, slug, reader_id="browser-1"))
    assert _count(client, slug, writer) == {"readCount": 3}

    response = client.request("DELETE", "/api/user", headers=leaving, json={"user": {"password": "jakejake"}})

    assert response.status_code == 204
    assert _count(client, slug, writer) == {"readCount": 2}
