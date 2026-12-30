"""`GET`, `PUT` ve `DELETE /api/articles/{slug}/reactions`."""
import pytest

PASSWORD = "jakejake"
TYPES = ("funny", "thought", "surprised", "moved")
ARTICLE_NOT_FOUND = {"errors": {"article": ["not found"]}}
FORBIDDEN = {"errors": {"reaction": ["forbidden"]}}
BLOCKED = {"errors": {"reaction": ["blocked"]}}
TYPE_BLANK = {"errors": {"type": ["can't be blank"]}}
TYPE_INVALID = {"errors": {"type": ["is invalid"]}}
METHODS = pytest.mark.parametrize("method", ["GET", "PUT", "DELETE"])
WRITES = pytest.mark.parametrize("method", ["PUT", "DELETE"])
FUTURE = "2099-01-15T12:30:00Z"


def _register(client, username):
    """Kullanıcıyı kaydeder ve `Authorization` header'ını döner."""
    user = {"username": username, "email": f"{username}@jake.jake", "password": PASSWORD}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _article(client, headers, title="How to train your dragon", **fields):
    article = {"title": title, "description": "d", "body": "b", **fields}
    response = client.post("/api/articles", headers=headers, json={"article": article})
    assert response.status_code == 201
    return response.json()["article"]["slug"]


def _setup(client):
    """`ali`nin yayımlanmış makalesi, `veli` ve `ayse`: `(headers, slug)`."""
    headers = {name: _register(client, name) for name in ("ali", "veli", "ayse")}
    return headers, _article(client, headers["ali"])


def _request(client, method, slug, headers=None, kind="funny"):
    body = {"json": {"reaction": {"type": kind}}} if method == "PUT" else {}
    return client.request(method, f"/api/articles/{slug}/reactions", headers=headers or {}, **body)


def _reactions(client, method, slug, headers=None, kind="funny"):
    response = _request(client, method, slug, headers, kind)
    assert response.status_code == 200, response.text
    return response.json()


def _state(mine=None, **counts):
    return {"reactions": {"counts": {**dict.fromkeys(TYPES, 0), **counts}, "mine": mine}}


# 1.2: endpoint'ler


@pytest.mark.parametrize("kind", TYPES)
def test_put_sets_reaction_and_repeating_it_changes_nothing(client, record_property, kind):
    record_property("wi", "add-article-reactions#1.2")
    headers, slug = _setup(client)

    assert _reactions(client, "GET", slug) == _state()

    first = _reactions(client, "PUT", slug, headers["veli"], kind)
    again = _reactions(client, "PUT", slug, headers["veli"], kind)

    assert first == again == _state(kind, **{kind: 1})
    assert _reactions(client, "GET", slug, headers["veli"]) == first


def test_put_with_other_type_replaces_reaction(client, record_property):
    record_property("wi", "add-article-reactions#1.2")
    headers, slug = _setup(client)
    _reactions(client, "PUT", slug, headers["veli"], "funny")
    _reactions(client, "PUT", slug, headers["ayse"], "funny")

    changed = _reactions(client, "PUT", slug, headers["veli"], "moved")

    assert changed == _state("moved", funny=1, moved=1)
    assert _reactions(client, "GET", slug, headers["ayse"]) == _state("funny", funny=1, moved=1)


def test_delete_removes_only_own_reaction_and_is_idempotent(client, record_property):
    record_property("wi", "add-article-reactions#1.2")
    headers, slug = _setup(client)
    _reactions(client, "PUT", slug, headers["veli"], "thought")
    _reactions(client, "PUT", slug, headers["ayse"], "thought")

    removed = _reactions(client, "DELETE", slug, headers["veli"])
    again = _reactions(client, "DELETE", slug, headers["veli"])

    assert removed == again == _state(thought=1)
    assert _reactions(client, "GET", slug, headers["ayse"]) == _state("thought", thought=1)


def test_reactions_are_counted_per_article(client, record_property):
    record_property("wi", "add-article-reactions#1.2")
    headers, slug = _setup(client)
    other = _article(client, headers["ali"], "öteki")

    _reactions(client, "PUT", slug, headers["veli"], "surprised")

    assert _reactions(client, "GET", other, headers["veli"]) == _state()


def test_counts_are_public_and_mine_belongs_to_viewer(client, record_property):
    record_property("wi", "add-article-reactions#1.2")
    headers, slug = _setup(client)
    _reactions(client, "PUT", slug, headers["veli"], "surprised")
    _reactions(client, "PUT", slug, headers["ayse"], "surprised")

    assert _reactions(client, "GET", slug) == _state(surprised=2)
    assert _reactions(client, "GET", slug, headers["veli"]) == _state("surprised", surprised=2)
    assert _reactions(client, "GET", slug, headers["ali"]) == _state(surprised=2)


@WRITES
@pytest.mark.parametrize(
    ("headers", "message"),
    [({}, "is missing"), ({"Authorization": "Token abc.def.ghi"}, "is invalid")],
    ids=["no-header", "bad-token"],
)
@pytest.mark.parametrize("exists", [True, False], ids=["existing", "missing"])
def test_write_checks_identity_first(client, record_property, method, headers, message, exists):
    record_property("wi", "add-article-reactions#1.2")
    _, slug = _setup(client)

    response = _request(client, method, slug if exists else "no-such-article", headers, "like")

    assert response.status_code == 401
    assert response.json() == {"errors": {"token": [message]}}
    assert _reactions(client, "GET", slug) == _state()


@METHODS
def test_missing_article_and_draft_are_not_found(client, record_property, method):
    record_property("wi", "add-article-reactions#1.2")
    headers, _ = _setup(client)
    draft = _article(client, headers["ali"], "taslak", draft=True)

    for slug in ("no-such-article", draft):
        for name in ("ali", "veli"):
            response = _request(client, method, slug, headers[name])

            assert response.status_code == 404
            assert response.json() == ARTICLE_NOT_FOUND


@WRITES
def test_author_cannot_react_to_own_article(client, record_property, method):
    record_property("wi", "add-article-reactions#1.2")
    headers, slug = _setup(client)

    # Yazarlık `type`tan önce kontrol edilir.
    for kind in ("funny", "like"):
        response = _request(client, method, slug, headers["ali"], kind)

        assert response.status_code == 403
        assert response.json() == FORBIDDEN
    assert _reactions(client, "GET", slug) == _state()


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ({}, TYPE_BLANK),
        ({"reaction": {}}, TYPE_BLANK),
        ({"reaction": {"type": ""}}, TYPE_BLANK),
        ({"reaction": {"type": None}}, TYPE_BLANK),
        ({"reaction": {"type": "like"}}, TYPE_INVALID),
        ({"reaction": {"type": 5}}, TYPE_INVALID),
        ({"reaction": {"type": True}}, TYPE_INVALID),
        ({"reaction": {"type": ["funny"]}}, TYPE_INVALID),
    ],
)
def test_missing_or_unknown_type_is_rejected_and_keeps_reaction(client, record_property, body, expected):
    record_property("wi", "add-article-reactions#1.2")
    headers, slug = _setup(client)
    _reactions(client, "PUT", slug, headers["veli"], "funny")

    response = client.put(f"/api/articles/{slug}/reactions", headers=headers["veli"], json=body)

    assert response.status_code == 422
    assert response.json() == expected
    assert _reactions(client, "GET", slug, headers["veli"]) == _state("funny", funny=1)


def test_reader_who_blocked_author_cannot_put_but_can_delete(client, record_property):
    record_property("wi", "add-article-reactions#1.2")
    headers, slug = _setup(client)
    _reactions(client, "PUT", slug, headers["veli"], "funny")
    assert client.post("/api/profiles/ali/block", headers=headers["veli"]).status_code == 200

    # Engel `type`tan önce kontrol edilir.
    for kind in ("moved", "funny", "like"):
        response = _request(client, "PUT", slug, headers["veli"], kind)

        assert response.status_code == 403
        assert response.json() == BLOCKED
    assert _reactions(client, "GET", slug, headers["veli"]) == _state("funny", funny=1)
    assert _reactions(client, "DELETE", slug, headers["veli"]) == _state()


def test_user_blocked_by_author_can_react(client, record_property):
    record_property("wi", "add-article-reactions#1.2")
    headers, slug = _setup(client)
    assert client.post("/api/profiles/veli/block", headers=headers["ali"]).status_code == 200

    assert _reactions(client, "PUT", slug, headers["veli"], "thought") == _state("thought", thought=1)


def test_reaction_notifies_nobody(client, record_property):
    record_property("wi", "add-article-reactions#1.2")
    headers, slug = _setup(client)

    _reactions(client, "PUT", slug, headers["veli"], "funny")
    _reactions(client, "PUT", slug, headers["veli"], "moved")

    response = client.get("/api/notifications", headers=headers["ali"])
    assert response.status_code == 200
    assert response.json()["notificationsCount"] == 0


# 1.5: silinmiş, zamanlanmış, geri alınan ve başlığı değişen makale


@METHODS
def test_scheduled_article_is_not_found(client, record_property, method):
    record_property("wi", "add-article-reactions#1.5")
    headers, _ = _setup(client)
    slug = _article(client, headers["ali"], "zamanlanmış", publishAt=FUTURE)

    for name in ("ali", "veli"):
        response = _request(client, method, slug, headers[name])

        assert response.status_code == 404
        assert response.json() == ARTICLE_NOT_FOUND


@METHODS
def test_trashed_article_is_not_found_and_restore_keeps_reactions(client, record_property, method):
    record_property("wi", "add-article-reactions#1.5")
    headers, slug = _setup(client)
    _reactions(client, "PUT", slug, headers["veli"], "moved")
    assert client.delete(f"/api/articles/{slug}", headers=headers["ali"]).status_code == 204

    response = _request(client, method, slug, headers["veli"])

    assert response.status_code == 404
    assert response.json() == ARTICLE_NOT_FOUND

    restored = client.post(f"/api/user/deleted-articles/{slug}/restore", headers=headers["ali"])
    assert restored.status_code == 200
    assert _reactions(client, "GET", slug, headers["veli"]) == _state("moved", moved=1)


def test_title_change_keeps_reactions(client, record_property):
    record_property("wi", "add-article-reactions#1.5")
    headers, slug = _setup(client)
    _reactions(client, "PUT", slug, headers["veli"], "surprised")

    response = client.put(f"/api/articles/{slug}", headers=headers["ali"], json={"article": {"title": "yeni başlık"}})
    assert response.status_code == 200
    renamed = response.json()["article"]["slug"]

    assert renamed != slug
    assert _reactions(client, "GET", renamed, headers["veli"]) == _state("surprised", surprised=1)
