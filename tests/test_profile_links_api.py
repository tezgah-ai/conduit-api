"""Profil adresleri (`links`): saklama, `PUT /api/user` doğrulaması, cevaplar, silme ve dışa aktarma."""
import pytest
from sqlalchemy import text

PASSWORD = "jakejake"
INVALID = ["is invalid"]
BLANK = ["can't be blank"]
TOO_MANY = ["can't have more than 5 items"]
NAME_TOO_LONG = ["is too long (maximum is 50 characters)"]
URL_TOO_LONG = ["is too long (maximum is 2000 characters)"]


def _register(client, username="jake", **extra):
    """Kullanıcıyı kaydeder; `Authorization` header'ını döner."""
    user = {"username": username, "email": f"{username}@jake.jake", "password": PASSWORD, **extra}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _link(name, url=None):
    return {"name": name, "url": url or f"https://example.com/{name}"}


def _links(*names):
    return [_link(name) for name in names]


def _url(length):
    prefix = "https://example.com/"
    return prefix + "a" * (length - len(prefix))


def _put(client, headers, **user):
    return client.put("/api/user", headers=headers, json={"user": user})


def _save(client, headers, links):
    response = _put(client, headers, links=links)
    assert response.status_code == 200, response.text
    return response.json()["user"]["links"]


def _current(client, headers):
    response = client.get("/api/user", headers=headers)
    assert response.status_code == 200
    return response.json()["user"]


def _profile(client, username="jake", headers=None):
    response = client.get(f"/api/profiles/{username}", headers=headers or {})
    assert response.status_code == 200
    return response.json()["profile"]


def _export(client, headers):
    response = client.get("/api/user/export", headers=headers)
    assert response.status_code == 200
    return response.json()


def _rows_containing(connection, marker):
    """Hangi tabloda saklandığına bakmadan, `marker` geçen satır sayısı."""
    tables = connection.execute(
        text(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema = current_schema() AND table_type = 'BASE TABLE'"
        )
    ).scalars().all()
    query = 'SELECT count(*) FROM "{}" AS t WHERE strpos(t::text, :marker) > 0'
    return sum(connection.execute(text(query.format(table)), {"marker": marker}).scalar_one() for table in tables)


# 1.1: saklama


def test_new_account_has_no_links(client, record_property):
    record_property("wi", "add-profile-links#1.1")
    headers = _register(client)

    assert _current(client, headers)["links"] == []
    assert _profile(client)["links"] == []


def test_links_are_stored_per_account_in_sent_order(client, record_property):
    record_property("wi", "add-profile-links#1.1")
    jake = _register(client)
    veli = _register(client, "veli")

    _save(client, jake, _links("c", "a", "b"))
    _save(client, veli, _links("x"))

    assert _current(client, jake)["links"] == _links("c", "a", "b")
    assert _current(client, veli)["links"] == _links("x")


def test_deleting_account_deletes_its_links(client, connection, record_property):
    record_property("wi", "add-profile-links#1.1")
    jake = _register(client)
    veli = _register(client, "veli")
    _save(client, jake, [_link("blog", "https://example.com/silinecek-adres")])
    _save(client, veli, [_link("blog", "https://example.com/kalacak-adres")])
    assert _rows_containing(connection, "silinecek-adres") > 0

    response = client.request("DELETE", "/api/user", headers=jake, json={"user": {"password": PASSWORD}})

    assert response.status_code == 204
    assert _rows_containing(connection, "silinecek-adres") == 0
    assert _current(client, veli)["links"] == [_link("blog", "https://example.com/kalacak-adres")]


# 1.2: doğrulama


@pytest.mark.parametrize(
    "value",
    ["x", None, [1], {}, 5, True, [None], [[]], [_link("a"), "b"]],
    ids=["text", "null", "number-item", "object", "number", "bool", "null-item", "list-item", "mixed"],
)
def test_links_of_wrong_type_are_invalid(client, record_property, value):
    record_property("wi", "add-profile-links#1.2")
    headers = _register(client)
    _save(client, headers, _links("eski"))

    response = _put(client, headers, links=value)

    assert response.status_code == 422
    assert response.json() == {"errors": {"links": INVALID}}
    assert _current(client, headers)["links"] == _links("eski")


def test_more_than_five_links_are_rejected(client, record_property):
    record_property("wi", "add-profile-links#1.2")
    headers = _register(client)
    _save(client, headers, _links("eski"))

    response = _put(client, headers, links=_links("a", "b", "c", "d", "e", "f"))

    assert response.status_code == 422
    assert response.json() == {"errors": {"links": TOO_MANY}}
    assert _current(client, headers)["links"] == _links("eski")
    assert _save(client, headers, _links("a", "b", "c", "d", "e")) == _links("a", "b", "c", "d", "e")


@pytest.mark.parametrize(
    ("item", "errors"),
    [
        ({"url": "https://example.com"}, {"linkName": BLANK}),
        ({"name": None, "url": "https://example.com"}, {"linkName": BLANK}),
        ({"name": "", "url": "https://example.com"}, {"linkName": BLANK}),
        ({"name": "   ", "url": "https://example.com"}, {"linkName": BLANK}),
        ({"name": 5, "url": "https://example.com"}, {"linkName": INVALID}),
        ({"name": "a"}, {"linkUrl": BLANK}),
        ({"name": "a", "url": None}, {"linkUrl": BLANK}),
        ({"name": "a", "url": "   "}, {"linkUrl": BLANK}),
        ({"name": "a", "url": 5}, {"linkUrl": INVALID}),
    ],
    ids=[
        "no-name", "null-name", "empty-name", "blank-name", "number-name",
        "no-url", "null-url", "blank-url", "number-url",
    ],
)
def test_missing_or_non_text_field_is_rejected(client, record_property, item, errors):
    record_property("wi", "add-profile-links#1.2")
    headers = _register(client)

    response = _put(client, headers, links=[_link("iyi"), item])

    assert response.status_code == 422
    assert response.json() == {"errors": errors}
    assert _current(client, headers)["links"] == []


@pytest.mark.parametrize(
    "url",
    [
        "javascript:alert(1)",
        "example.com",
        "//example.com",
        "ftp://example.com",
        "mailto:jake@jake.jake",
        "https://",
        "https://example.com/a b",
        "https://example.com/a\nb",
        "https://[example.com",
    ],
    ids=["javascript", "no-scheme", "relative", "ftp", "mailto", "no-host", "space", "newline", "unparsable"],
)
def test_bad_web_address_is_rejected(client, record_property, url):
    record_property("wi", "add-profile-links#1.2")
    headers = _register(client)

    response = _put(client, headers, links=[{"name": "a", "url": url}])

    assert response.status_code == 422
    assert response.json() == {"errors": {"linkUrl": INVALID}}
    assert _current(client, headers)["links"] == []


@pytest.mark.parametrize("url", ["http://example.com", "https://example.com/yol?q=1#bolum"])
def test_http_and_https_addresses_are_accepted(client, record_property, url):
    record_property("wi", "add-profile-links#1.2")
    headers = _register(client)

    assert _save(client, headers, [{"name": "a", "url": url}]) == [{"name": "a", "url": url}]


@pytest.mark.parametrize(
    ("item", "errors"),
    [
        ({"name": "a" * 51, "url": "https://example.com"}, {"linkName": NAME_TOO_LONG}),
        ({"name": "a", "url": _url(2001)}, {"linkUrl": URL_TOO_LONG}),
    ],
    ids=["name", "url"],
)
def test_too_long_field_is_rejected(client, record_property, item, errors):
    record_property("wi", "add-profile-links#1.2")
    headers = _register(client)

    response = _put(client, headers, links=[item])

    assert response.status_code == 422
    assert response.json() == {"errors": errors}
    assert _current(client, headers)["links"] == []


def test_length_limits_apply_after_stripping(client, record_property):
    record_property("wi", "add-profile-links#1.2")
    headers = _register(client)
    name, url = "a" * 50, _url(2000)

    saved = _save(client, headers, [{"name": f"  {name}  ", "url": f"  {url}  "}])

    assert saved == [{"name": name, "url": url}]
    assert _current(client, headers)["links"] == saved


def test_unknown_keys_of_a_link_are_ignored(client, record_property):
    record_property("wi", "add-profile-links#1.2")
    headers = _register(client)

    saved = _save(client, headers, [{**_link("a"), "id": 99, "position": 7, "icon": "x"}, _link("b")])

    assert saved == _links("a", "b")
    assert _current(client, headers)["links"] == _links("a", "b")


def test_link_errors_are_reported_with_other_field_errors(client, record_property):
    record_property("wi", "add-profile-links#1.2")
    headers = _register(client)

    response = _put(client, headers, email="not-an-email", links="x")

    assert response.status_code == 422
    assert response.json() == {"errors": {"email": INVALID, "links": INVALID}}


def test_rejected_links_change_no_field(client, record_property):
    record_property("wi", "add-profile-links#1.2")
    headers = _register(client)
    _save(client, headers, _links("eski"))

    response = _put(client, headers, bio="yeni", username="yeniad", links=[{"name": "a", "url": "example.com"}])

    assert response.status_code == 422
    user = _current(client, headers)
    assert user["bio"] is None
    assert user["username"] == "jake"
    assert user["links"] == _links("eski")


# 1.3: listenin yerine yazılması


def test_sent_list_replaces_the_old_one(client, record_property):
    record_property("wi", "add-profile-links#1.3")
    headers = _register(client)
    _save(client, headers, _links("a", "b", "c"))

    for links in (_links("c", "a", "b"), _links("b"), _links("d", "b"), []):
        assert _save(client, headers, links) == links
        assert _current(client, headers)["links"] == links
        assert _profile(client)["links"] == links


def test_update_without_links_keeps_them(client, record_property):
    record_property("wi", "add-profile-links#1.3")
    headers = _register(client)
    _save(client, headers, _links("b", "a"))

    for fields in ({"bio": "yeni"}, {}):
        response = _put(client, headers, **fields)

        assert response.status_code == 200
        assert response.json()["user"]["links"] == _links("b", "a")


def test_links_and_other_fields_are_saved_together(client, record_property):
    record_property("wi", "add-profile-links#1.3")
    headers = _register(client)

    response = _put(client, headers, bio="yeni", links=_links("a"))

    assert response.status_code == 200
    user = _current(client, headers)
    assert user["bio"] == "yeni"
    assert user["links"] == _links("a")


def test_conflicting_update_does_not_change_links(client, record_property):
    record_property("wi", "add-profile-links#1.3")
    _register(client, "veli")
    headers = _register(client)
    _save(client, headers, _links("eski"))

    response = _put(client, headers, username="veli", links=_links("yeni"))

    assert response.status_code == 409
    assert _current(client, headers)["links"] == _links("eski")


# 1.4: cevaplar


def test_every_user_response_has_links(client, record_property):
    record_property("wi", "add-profile-links#1.4")
    account = {"username": "jake", "email": "jake@jake.jake", "password": PASSWORD}

    registered = client.post("/api/users", json={"user": account})

    assert registered.status_code == 201
    assert registered.json()["user"]["links"] == []
    headers = {"Authorization": f"Token {registered.json()['user']['token']}"}
    _save(client, headers, _links("a", "b"))

    logged_in = client.post("/api/users/login", json={"user": {"email": account["email"], "password": PASSWORD}})

    assert logged_in.status_code == 200
    assert logged_in.json()["user"]["links"] == _links("a", "b")
    assert _current(client, headers)["links"] == _links("a", "b")


def test_every_profile_response_has_links_of_the_profile_owner(client, record_property):
    record_property("wi", "add-profile-links#1.4")
    owner = _register(client, "anna")
    viewer = _register(client)
    _save(client, owner, _links("b", "a"))
    _save(client, viewer, _links("baska"))
    path = "/api/profiles/anna"

    assert _profile(client, "anna")["links"] == _links("b", "a")
    assert _profile(client, "anna", viewer)["links"] == _links("b", "a")
    for method, action in (("POST", "follow"), ("DELETE", "follow"), ("POST", "block"), ("DELETE", "block")):
        response = client.request(method, f"{path}/{action}", headers=viewer)

        assert response.status_code == 200
        assert response.json()["profile"]["links"] == _links("b", "a")


def test_author_objects_and_exported_user_have_no_links(client, record_property):
    record_property("wi", "add-profile-links#1.4")
    headers = _register(client)
    _save(client, headers, _links("a"))
    article = {"title": "t", "description": "d", "body": "b"}
    created = client.post("/api/articles", headers=headers, json={"article": article})
    assert created.status_code == 201
    slug = created.json()["article"]["slug"]
    comment = client.post(f"/api/articles/{slug}/comments", headers=headers, json={"comment": {"body": "yorum"}})
    assert comment.status_code == 201

    assert _current(client, headers)["links"] == _links("a")
    assert "links" not in created.json()["article"]["author"]
    assert "links" not in client.get(f"/api/articles/{slug}").json()["article"]["author"]
    assert "links" not in comment.json()["comment"]["author"]
    assert "links" not in _export(client, headers)["user"]


# 1.5: dışa aktarma


def test_export_has_own_links_in_saved_order_at_top_level(client, record_property):
    record_property("wi", "add-profile-links#1.5")
    ali = _register(client, "ali")
    veli = _register(client, "veli")
    _save(client, ali, _links("b", "a"))

    assert _export(client, ali)["links"] == _links("b", "a")
    assert _export(client, veli)["links"] == []


# 1.6: doğrulama, sıra ve dışa aktarma birlikte


def test_reordered_links_survive_a_rejected_update_and_are_exported(client, record_property):
    record_property("wi", "add-profile-links#1.6")
    headers = _register(client)
    _save(client, headers, _links("a", "b", "c"))
    _save(client, headers, _links("c", "a", "b"))

    rejected = _put(client, headers, links=[{"name": "a", "url": "javascript:alert(1)"}])

    assert rejected.status_code == 422
    assert _export(client, headers)["links"] == _links("c", "a", "b")
    assert _profile(client)["links"] == _links("c", "a", "b")
