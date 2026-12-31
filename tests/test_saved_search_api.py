"""Kayıtlı aramalar: `GET`/`POST /api/user/saved-searches`, `PUT`/`DELETE /api/user/saved-searches/{id}`."""
import pytest

URL = "/api/user/saved-searches"
NOT_FOUND = {"errors": {"savedSearch": ["not found"]}}
LIMIT_REACHED = {"errors": {"savedSearches": ["limit reached"]}}
TAKEN = {"errors": {"searchName": ["has already been taken"]}}
BLANK_NAME = {"errors": {"searchName": ["can't be blank"]}}
LONG_NAME = {"errors": {"searchName": ["is too long (maximum is 50 characters)"]}}


def _register(client, username="ali"):
    user = {"username": username, "email": f"{username}@jake.jake", "password": "jakejake"}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _post(client, headers, name="Go", q="golang", **fields):
    return client.post(URL, headers=headers, json={"savedSearch": {"name": name, "q": q, **fields}})


def _create(client, headers, name="Go", q="golang", **fields):
    response = _post(client, headers, name, q, **fields)
    assert response.status_code == 201, response.text
    return response.json()["savedSearch"]


def _rename(client, headers, search_id, name):
    return client.put(f"{URL}/{search_id}", headers=headers, json={"savedSearch": {"name": name}})


def _list(client, headers):
    response = client.get(URL, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()["savedSearches"]


def _values(item):
    return {key: item[key] for key in ("id", "name", "q", "period", "sort")}


def test_created_search_is_stripped_and_returned_with_its_filters(client, record_property):
    record_property("wi", "add-saved-searches#1.2")
    ali = _register(client)

    created = _create(client, ali, "  Go yazıları  ", "  golang  ", period="week", sort="favorites")

    assert type(created["id"]) is int
    assert _values(created) == {
        "id": created["id"],
        "name": "Go yazıları",
        "q": "golang",
        "period": "week",
        "sort": "favorites",
    }
    assert [_values(item) for item in _list(client, ali)] == [_values(created)]


@pytest.mark.parametrize("period", ["week", "month", "year", None])
def test_every_period_is_accepted(client, record_property, period):
    record_property("wi", "add-saved-searches#1.2")
    ali = _register(client)

    assert _create(client, ali, period=period, sort=None)["period"] == period


def test_searches_are_listed_oldest_first_and_only_to_their_owner(client, record_property):
    record_property("wi", "add-saved-searches#1.2")
    ali, veli = _register(client), _register(client, "veli")
    assert _list(client, ali) == []
    _create(client, ali, "B", period="week", sort="favorites")
    _create(client, veli, "Başkasının")
    _create(client, ali, "A")

    found = _list(client, ali)

    assert [item["name"] for item in found] == ["B", "A"]
    assert (found[1]["period"], found[1]["sort"]) == (None, None)
    assert [item["name"] for item in _list(client, veli)] == ["Başkasının"]


def test_longest_name_and_query_are_accepted_after_stripping(client, record_property):
    record_property("wi", "add-saved-searches#1.2")
    ali = _register(client)

    created = _create(client, ali, f"  {'ş' * 50}  ", f"  {'q' * 100}  ")

    assert (created["name"], created["q"]) == ("ş" * 50, "q" * 100)


@pytest.mark.parametrize(
    ("fields", "expected"),
    [
        ({"name": "   "}, BLANK_NAME),
        ({"name": None}, BLANK_NAME),
        ({"name": "a" * 51}, LONG_NAME),
        ({"q": "   "}, {"errors": {"q": ["can't be blank"]}}),
        ({"q": None}, {"errors": {"q": ["can't be blank"]}}),
        ({"q": "a" * 101}, {"errors": {"q": ["is too long (maximum is 100 characters)"]}}),
        ({"period": "abc"}, {"errors": {"period": ["is invalid"]}}),
        ({"period": ""}, {"errors": {"period": ["is invalid"]}}),
        ({"period": ["week"]}, {"errors": {"period": ["is invalid"]}}),
        ({"sort": 5}, {"errors": {"sort": ["is invalid"]}}),
        ({"sort": "newest"}, {"errors": {"sort": ["is invalid"]}}),
    ],
    ids=[
        "blank-name",
        "null-name",
        "long-name",
        "blank-q",
        "null-q",
        "long-q",
        "unknown-period",
        "empty-period",
        "list-period",
        "number-sort",
        "unknown-sort",
    ],
)
def test_invalid_field_is_rejected_and_nothing_is_saved(client, record_property, fields, expected):
    record_property("wi", "add-saved-searches#1.2")
    ali = _register(client)

    response = _post(client, ali, **fields)

    assert response.status_code == 422
    assert response.json() == expected
    assert _list(client, ali) == []


@pytest.mark.parametrize(
    ("fields", "error_field"),
    [({"name": 5}, "searchName"), ({"name": "a\x00b"}, "searchName"), ({"q": 5}, "q"), ({"q": "a\x00b"}, "q")],
    ids=["number-name", "nul-name", "number-q", "nul-q"],
)
def test_unstorable_text_is_rejected(client, record_property, fields, error_field):
    record_property("wi", "add-saved-searches#1.2")
    ali = _register(client)

    response = _post(client, ali, **fields)

    assert response.status_code == 422
    assert set(response.json()["errors"]) == {error_field}
    assert _list(client, ali) == []


@pytest.mark.parametrize("body", [{}, {"savedSearch": "Go"}, []], ids=["empty", "not-object", "list"])
def test_body_without_saved_search_object_is_rejected(client, record_property, body):
    record_property("wi", "add-saved-searches#1.2")
    ali = _register(client)

    response = client.post(URL, headers=ali, json=body)

    assert response.status_code == 422
    assert "searchName" in response.json()["errors"]
    assert _list(client, ali) == []


@pytest.mark.parametrize(
    ("first", "second"), [("İş", "iş"), ("IŞIK", "ışık"), ("Tatil", "  TATİL  ")], ids=["dotted", "dotless", "padded"]
)
def test_name_is_unique_per_user_with_turkish_letter_case(client, record_property, first, second):
    record_property("wi", "add-saved-searches#1.3")
    ali, veli = _register(client), _register(client, "veli")
    _create(client, ali, first)

    response = _post(client, ali, second, "rust")

    assert response.status_code == 422
    assert response.json() == TAKEN
    assert [item["name"] for item in _list(client, ali)] == [first]
    assert _post(client, veli, first).status_code == 201


def test_dotted_and_dotless_i_are_different_names(client, record_property):
    record_property("wi", "add-saved-searches#1.3")
    ali = _register(client)
    _create(client, ali, "İş")

    _create(client, ali, "Iş")

    assert [item["name"] for item in _list(client, ali)] == ["İş", "Iş"]


def test_eleventh_search_is_refused_until_one_is_deleted(client, record_property):
    record_property("wi", "add-saved-searches#1.3")
    ali, veli = _register(client), _register(client, "veli")
    created = [_create(client, ali, f"arama {number}") for number in range(10)]

    refused = _post(client, ali, "on birinci")

    assert refused.status_code == 422
    assert refused.json() == LIMIT_REACHED
    assert len(_list(client, ali)) == 10
    assert _post(client, veli, "on birinci").status_code == 201
    assert client.delete(f"{URL}/{created[0]['id']}", headers=ali).status_code == 204
    assert _post(client, ali, "on birinci").status_code == 201


def test_name_errors_come_before_the_limit(client, record_property):
    record_property("wi", "add-saved-searches#1.3")
    ali = _register(client)
    for number in range(10):
        _create(client, ali, f"arama {number}")

    blank = _post(client, ali, "   ")
    taken = _post(client, ali, "arama 0")

    assert (blank.status_code, blank.json()) == (422, BLANK_NAME)
    assert (taken.status_code, taken.json()) == (422, TAKEN)


def test_renaming_changes_only_the_name_and_keeps_the_order(client, record_property):
    record_property("wi", "add-saved-searches#1.2")
    ali = _register(client)
    first = _create(client, ali, "Go", period="week", sort="favorites")
    _create(client, ali, "Rust", "rust")
    body = {"savedSearch": {"name": "  Gopher  ", "q": "rust", "period": "year", "sort": None}}

    response = client.put(f"{URL}/{first['id']}", headers=ali, json=body)

    assert response.status_code == 200
    expected = {**_values(first), "name": "Gopher"}
    assert _values(response.json()["savedSearch"]) == expected
    found = _list(client, ali)
    assert [item["name"] for item in found] == ["Gopher", "Rust"]
    assert _values(found[0]) == expected


@pytest.mark.parametrize(
    ("name", "expected"),
    [("tatil", TAKEN), ("   ", BLANK_NAME), (None, BLANK_NAME), ("a" * 51, LONG_NAME)],
    ids=["taken", "blank", "null", "long"],
)
def test_invalid_new_name_leaves_the_search_unchanged(client, record_property, name, expected):
    record_property("wi", "add-saved-searches#1.2")
    ali = _register(client)
    _create(client, ali, "Tatil")
    work = _create(client, ali, "İş")

    response = _rename(client, ali, work["id"], name)

    assert response.status_code == 422
    assert response.json() == expected
    assert [item["name"] for item in _list(client, ali)] == ["Tatil", "İş"]


def test_search_can_be_renamed_to_another_case_of_its_own_name(client, record_property):
    record_property("wi", "add-saved-searches#1.3")
    ali = _register(client)
    work = _create(client, ali, "İş")

    response = _rename(client, ali, work["id"], "İŞ")

    assert response.status_code == 200
    assert response.json()["savedSearch"]["name"] == "İŞ"


def test_renamed_search_frees_its_old_name_and_holds_the_new_one(client, record_property):
    record_property("wi", "add-saved-searches#1.3")
    ali = _register(client)
    search = _create(client, ali, "Go")
    assert _rename(client, ali, search["id"], "Gopher").status_code == 200

    taken = _post(client, ali, "GOPHER")

    assert (taken.status_code, taken.json()) == (422, TAKEN)
    assert _post(client, ali, "Go").status_code == 201


def test_deleted_search_is_gone_and_deleting_again_is_not_found(client, record_property):
    record_property("wi", "add-saved-searches#1.2")
    ali = _register(client)
    holiday = _create(client, ali, "Tatil")
    _create(client, ali, "İş")

    response = client.delete(f"{URL}/{holiday['id']}", headers=ali)

    assert response.status_code == 204
    assert [item["name"] for item in _list(client, ali)] == ["İş"]
    again = client.delete(f"{URL}/{holiday['id']}", headers=ali)
    assert (again.status_code, again.json()) == (404, NOT_FOUND)


@pytest.mark.parametrize("name", ["Benim", "   "], ids=["valid-name", "blank-name"])
def test_another_users_search_is_not_found_and_unchanged(client, record_property, name):
    record_property("wi", "add-saved-searches#1.2")
    ali, veli = _register(client), _register(client, "veli")
    holiday = _create(client, ali, "Tatil")

    renamed = _rename(client, veli, holiday["id"], name)
    deleted = client.delete(f"{URL}/{holiday['id']}", headers=veli)

    assert (renamed.status_code, renamed.json()) == (404, NOT_FOUND)
    assert (deleted.status_code, deleted.json()) == (404, NOT_FOUND)
    assert _list(client, veli) == []
    assert [item["name"] for item in _list(client, ali)] == ["Tatil"]


@pytest.mark.parametrize("method", ["PUT", "DELETE"])
@pytest.mark.parametrize(
    "search_id",
    ["abc", "-1", "1.5", "0", "2147483647", "2147483648", "9" * 5000],
    ids=["text", "negative", "decimal", "zero", "max-int", "over-int", "very-long"],
)
def test_id_that_matches_no_search_is_not_found(client, record_property, method, search_id):
    record_property("wi", "add-saved-searches#1.2")
    ali = _register(client)
    body = {"savedSearch": {"name": "Gopher"}} if method == "PUT" else None

    response = client.request(method, f"{URL}/{search_id}", headers=ali, json=body)

    assert response.status_code == 404
    assert response.json() == NOT_FOUND


@pytest.mark.parametrize(
    ("method", "path"),
    [("GET", URL), ("POST", URL), ("PUT", f"{URL}/1"), ("DELETE", f"{URL}/1")],
    ids=["list", "create", "rename", "delete"],
)
@pytest.mark.parametrize(
    ("headers", "message"),
    [({}, "is missing"), ({"Authorization": "Token abc.def.ghi"}, "is invalid")],
    ids=["no-token", "bad-token"],
)
def test_token_is_required(client, record_property, method, path, headers, message):
    record_property("wi", "add-saved-searches#1.2")

    response = client.request(method, path, headers=headers)

    assert response.status_code == 401
    assert response.json() == {"errors": {"token": [message]}}
