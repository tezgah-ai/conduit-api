"""Anket adresleri: `/api/articles/{slug}/poll` ve `/api/articles/{slug}/poll/vote`."""
import pytest

PASSWORD = "jakejake"
BLANK = "can't be blank"
INVALID = "is invalid"
COUNT = "must have 2 to 5 items"
DUPLICATES = "has duplicates"
ARTICLE_NOT_FOUND = {"errors": {"article": ["not found"]}}
POLL_NOT_FOUND = {"errors": {"poll": ["not found"]}}
FORBIDDEN = {"errors": {"article": ["forbidden"]}}
HAS_VOTES = {"errors": {"poll": ["has votes"]}}
ALREADY_VOTED = {"errors": {"poll": ["already voted"]}}
TOKEN_MISSING = {"errors": {"token": ["is missing"]}}
TOKEN_INVALID = {"errors": {"token": ["is invalid"]}}
BAD_TOKEN = {"Authorization": "Token abc.def.ghi"}


def _register(client, username):
    user = {"username": username, "email": f"{username}@jake.jake", "password": PASSWORD}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _article(client, headers, title="yazı", **fields):
    article = {"title": title, "description": "d", "body": "b", **fields}
    response = client.post("/api/articles", headers=headers, json={"article": article})
    assert response.status_code == 201
    return response.json()["article"]["slug"]


def _url(slug):
    return f"/api/articles/{slug}/poll"


def _body(question="Hangisi?", options=("Go", "Rust")):
    return {"poll": {"question": question, "options": list(options)}}


def _put(client, headers, slug, **fields):
    return client.put(_url(slug), headers=headers, json=_body(**fields))


def _create_poll(client, headers, slug, **fields):
    response = _put(client, headers, slug, **fields)
    assert response.status_code == 200
    return response.json()["poll"]


def _ids(poll):
    return [option["id"] for option in poll["options"]]


def _vote(client, headers, slug, option_id):
    return client.post(f"{_url(slug)}/vote", headers=headers, json={"vote": {"optionId": option_id}})


def _read(client, slug, headers=None):
    response = client.get(_url(slug), headers=headers or {})
    assert response.status_code == 200
    return response.json()["poll"]


def _percents(poll):
    return [option["percent"] for option in poll["options"]]


def _texts(poll):
    return [option["text"] for option in poll["options"]]


def _delete_account(client, headers):
    response = client.request("DELETE", "/api/user", headers=headers, json={"user": {"password": PASSWORD}})
    assert response.status_code == 204


@pytest.fixture
def author(client):
    return _register(client, "yazar")


@pytest.fixture
def reader(client):
    return _register(client, "okuyucu")


@pytest.fixture
def slug(client, author):
    return _article(client, author)


# 1.2: okuma, ekleme, değiştirme, kaldırma


def test_put_stores_stripped_values_in_order_and_get_returns_them(client, author, slug, record_property):
    record_property("wi", "add-article-polls#1.2")

    created = _create_poll(client, author, slug, question="  Hangisi? ", options=[" Zig", "Go ", " Rust "])

    assert created["question"] == "Hangisi?"
    assert _texts(created) == ["Zig", "Go", "Rust"]
    assert all(type(option["id"]) is int for option in created["options"])
    assert created["totalVotes"] == 0
    assert created["votedOptionId"] is None
    stored = _read(client, slug)
    assert (stored["question"], _texts(stored), _ids(stored)) == ("Hangisi?", ["Zig", "Go", "Rust"], _ids(created))


def test_get_without_poll_returns_null(client, slug, record_property):
    record_property("wi", "add-article-polls#1.2")

    response = client.get(_url(slug))

    assert response.status_code == 200
    assert response.json() == {"poll": None}


def test_longest_question_and_option_are_accepted(client, author, slug, record_property):
    record_property("wi", "add-article-polls#1.2")

    created = _create_poll(client, author, slug, question="s" * 200, options=["a" * 100, "b", "c", "d", "e"])

    assert created["question"] == "s" * 200
    assert _texts(created) == ["a" * 100, "b", "c", "d", "e"]


@pytest.mark.parametrize(
    ("body", "errors"),
    [
        ({}, {"question": [BLANK], "options": [BLANK]}),
        (_body("   ", ["a", " "]), {"question": [BLANK], "options": [BLANK]}),
        (_body(options=["a"]), {"options": [COUNT]}),
        (_body(options=list("abcdef")), {"options": [COUNT]}),
        (_body("s" * 201), {"question": ["is too long (maximum is 200 characters)"]}),
        (_body(options=["a" * 101, "b"]), {"options": ["is too long (maximum is 100 characters)"]}),
        (_body(5), {"question": [INVALID]}),
        ({"poll": {"question": "s", "options": "a"}}, {"options": [INVALID]}),
        (_body(options=["a", 5]), {"options": [INVALID]}),
        (_body(options=["Evet", "evet "]), {"options": [DUPLICATES]}),
    ],
    ids=[
        "empty", "blank", "one-option", "six-options", "long-question", "long-option",
        "number-question", "string-options", "number-option", "duplicates",
    ],
)
def test_put_rejects_invalid_fields_without_changing_the_poll(client, author, slug, record_property, body, errors):
    record_property("wi", "add-article-polls#1.2")
    before = _create_poll(client, author, slug)

    response = client.put(_url(slug), headers=author, json=body)

    assert response.status_code == 422
    assert response.json() == {"errors": errors}
    assert _read(client, slug, author) == before


@pytest.mark.parametrize(
    ("content", "field"),
    [
        (b'{"poll": {"question": "a\\u0000b", "options": ["a", "b"]}}', "question"),
        (b'{"poll": {"question": "\\ud800", "options": ["a", "b"]}}', "question"),
        (b'{"poll": {"question": "s", "options": ["a\\u0000b", "b"]}}', "options"),
        (b'{"poll": {"question": "s", "options": ["a", "\\ud800"]}}', "options"),
    ],
    ids=["nul-question", "surrogate-question", "nul-option", "surrogate-option"],
)
def test_put_rejects_text_that_cannot_be_stored(client, author, slug, record_property, content, field):
    record_property("wi", "add-article-polls#1.2")

    response = client.put(_url(slug), headers={**author, "Content-Type": "application/json"}, content=content)

    assert response.status_code == 422
    assert response.json() == {"errors": {field: [INVALID]}}
    assert _read(client, slug) is None


def test_poll_without_votes_can_be_changed_and_removed(client, author, slug, record_property):
    record_property("wi", "add-article-polls#1.2")
    _create_poll(client, author, slug)

    changed = _put(client, author, slug, question="Yeni?", options=["C", "D", "E"])

    assert changed.status_code == 200
    assert changed.json()["poll"]["question"] == "Yeni?"
    assert _texts(_read(client, slug)) == ["C", "D", "E"]
    for _ in range(2):
        response = client.delete(_url(slug), headers=author)
        assert response.status_code == 204
    assert _read(client, slug) is None


def test_poll_with_votes_cannot_be_changed_or_removed(client, author, reader, slug, record_property):
    record_property("wi", "add-article-polls#1.2")
    poll = _create_poll(client, author, slug)
    assert _vote(client, reader, slug, _ids(poll)[0]).status_code == 200
    before = _read(client, slug, author)

    responses = [
        _put(client, author, slug, question="Yeni?", options=["C", "D"]),
        _put(client, author, slug),
        client.delete(_url(slug), headers=author),
    ]

    assert [response.status_code for response in responses] == [403, 403, 403]
    assert [response.json() for response in responses] == [HAS_VOTES] * 3
    assert _read(client, slug, author) == before


@pytest.mark.parametrize("method", ["PUT", "DELETE"])
def test_management_checks_token_article_and_author_before_fields(client, author, reader, slug, record_property, method):
    record_property("wi", "add-article-polls#1.2")
    _create_poll(client, author, slug)
    draft = _article(client, author, "taslak", draft=True)
    _create_poll(client, author, draft)

    def call(target, headers):
        return client.request(method, _url(target), headers=headers, json={})

    for target, headers, status, expected in (
        ("yok", {}, 401, TOKEN_MISSING),
        ("yok", BAD_TOKEN, 401, TOKEN_INVALID),
        (slug, {}, 401, TOKEN_MISSING),
        ("yok", reader, 404, ARTICLE_NOT_FOUND),
        (draft, reader, 404, ARTICLE_NOT_FOUND),
        (slug, reader, 403, FORBIDDEN),
    ):
        response = call(target, headers)
        assert (response.status_code, response.json()) == (status, expected)
    assert _texts(_read(client, slug)) == ["Go", "Rust"]
    assert _texts(_read(client, draft, author)) == ["Go", "Rust"]


def test_poll_of_a_draft_is_visible_only_to_its_author(client, author, reader, record_property):
    record_property("wi", "add-article-polls#1.2")
    draft = _article(client, author, "taslak", draft=True)
    _create_poll(client, author, draft)

    assert _read(client, draft, author)["question"] == "Hangisi?"
    for headers in ({}, reader):
        response = client.get(_url(draft), headers=headers)
        assert (response.status_code, response.json()) == (404, ARTICLE_NOT_FOUND)


def test_poll_of_a_deleted_article_is_not_found_until_restored(client, author, reader, slug, record_property):
    record_property("wi", "add-article-polls#1.2")
    poll = _create_poll(client, author, slug)
    assert _vote(client, reader, slug, _ids(poll)[1]).status_code == 200
    before = _read(client, slug, author)
    assert client.delete(f"/api/articles/{slug}", headers=author).status_code == 204

    responses = [
        client.get(_url(slug), headers=author),
        _put(client, author, slug),
        client.delete(_url(slug), headers=author),
        _vote(client, author, slug, _ids(poll)[0]),
    ]

    assert [(response.status_code, response.json()) for response in responses] == [(404, ARTICLE_NOT_FOUND)] * 4
    assert client.post(f"/api/user/deleted-articles/{slug}/restore", headers=author).status_code == 200
    assert _read(client, slug, author) == before


# 1.3: oy verme ve sonuçlar


def test_vote_returns_results_and_hides_them_from_non_voters(client, author, reader, slug, record_property):
    record_property("wi", "add-article-polls#1.3")
    first, second = _ids(_create_poll(client, author, slug))

    response = _vote(client, reader, slug, second)

    assert response.status_code == 200
    voted = response.json()["poll"]
    assert (voted["question"], _texts(voted), _ids(voted)) == ("Hangisi?", ["Go", "Rust"], [first, second])
    assert (_percents(voted), voted["totalVotes"], voted["votedOptionId"]) == ([0, 100], 1, second)
    assert _read(client, slug, reader) == voted
    for headers in ({}, _register(client, "baska")):
        hidden = _read(client, slug, headers)
        assert (hidden["question"], _texts(hidden)) == ("Hangisi?", ["Go", "Rust"])
        assert (_percents(hidden), hidden["totalVotes"], hidden["votedOptionId"]) == ([None, None], None, None)


def test_author_sees_results_without_voting_and_without_voter_names(client, author, reader, slug, record_property):
    record_property("wi", "add-article-polls#1.3")
    first = _ids(_create_poll(client, author, slug))[0]
    assert _vote(client, reader, slug, first).status_code == 200

    response = client.get(_url(slug), headers=author)

    poll = response.json()["poll"]
    assert (_percents(poll), poll["totalVotes"], poll["votedOptionId"]) == ([100, 0], 1, None)
    assert "okuyucu" not in response.text


def test_author_can_vote(client, author, slug, record_property):
    record_property("wi", "add-article-polls#1.3")
    first = _ids(_create_poll(client, author, slug))[0]

    response = _vote(client, author, slug, first)

    assert response.status_code == 200
    assert response.json()["poll"]["votedOptionId"] == first


@pytest.mark.parametrize(
    ("votes", "expected"),
    [((2, 1, 0), [67, 33, 0]), ((1, 7, 0), [13, 88, 0]), ((5, 3, 0), [63, 38, 0])],
    ids=["thirds", "half-up-low", "half-up-high"],
)
def test_percentages_are_rounded_half_up(client, author, slug, record_property, votes, expected):
    record_property("wi", "add-article-polls#1.3")
    ids = _ids(_create_poll(client, author, slug, options=["A", "B", "C"]))
    choices = [option_id for option_id, count in zip(ids, votes) for _ in range(count)]

    for number, option_id in enumerate(choices):
        assert _vote(client, _register(client, f"secmen{number}"), slug, option_id).status_code == 200

    poll = _read(client, slug, author)
    assert (_percents(poll), poll["totalVotes"]) == (expected, len(choices))


def test_second_vote_is_refused_and_changes_nothing(client, author, reader, slug, record_property):
    record_property("wi", "add-article-polls#1.3")
    first, second = _ids(_create_poll(client, author, slug))
    assert _vote(client, reader, slug, first).status_code == 200

    for option_id in (second, first):
        response = _vote(client, reader, slug, option_id)
        assert (response.status_code, response.json()) == (403, ALREADY_VOTED)

    poll = _read(client, slug, reader)
    assert (poll["votedOptionId"], poll["totalVotes"]) == (first, 1)


def test_vote_checks_token_published_article_and_poll_in_order(client, author, reader, slug, record_property):
    record_property("wi", "add-article-polls#1.3")
    option_id = _ids(_create_poll(client, author, slug))[0]
    draft = _article(client, author, "taslak", draft=True)
    draft_option = _ids(_create_poll(client, author, draft))[0]
    empty = _article(client, author, "anketsiz")

    for target, headers, option, status, expected in (
        ("yok", {}, option_id, 401, TOKEN_MISSING),
        (slug, BAD_TOKEN, option_id, 401, TOKEN_INVALID),
        ("yok", reader, option_id, 404, ARTICLE_NOT_FOUND),
        (draft, author, draft_option, 404, ARTICLE_NOT_FOUND),
        (empty, reader, option_id, 404, POLL_NOT_FOUND),
    ):
        response = _vote(client, headers, target, option)
        assert (response.status_code, response.json()) == (status, expected)
    assert _read(client, slug, author)["totalVotes"] == 0


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ({}, BLANK),
        ({"vote": {}}, BLANK),
        ({"vote": {"optionId": None}}, BLANK),
        ({"vote": {"optionId": "x"}}, INVALID),
        ({"vote": {"optionId": 1.5}}, INVALID),
        ({"vote": {"optionId": True}}, INVALID),
        ({"vote": {"optionId": 0}}, INVALID),
        ({"vote": {"optionId": 10**30}}, INVALID),
    ],
    ids=["empty", "no-id", "null", "string", "fraction", "boolean", "unknown", "huge"],
)
def test_vote_rejects_invalid_option(client, author, reader, slug, record_property, body, message):
    record_property("wi", "add-article-polls#1.3")
    _create_poll(client, author, slug)

    response = client.post(f"{_url(slug)}/vote", headers=reader, json=body)

    assert response.status_code == 422
    assert response.json() == {"errors": {"optionId": [message]}}
    assert _read(client, slug, author)["totalVotes"] == 0


def test_vote_rejects_options_of_another_poll_and_replaced_options(client, author, reader, slug, record_property):
    record_property("wi", "add-article-polls#1.3")
    old = _ids(_create_poll(client, author, slug))[0]
    other = _ids(_create_poll(client, author, _article(client, author, "öteki")))[0]
    _create_poll(client, author, slug, options=["C", "D"])

    for option_id in (old, other, str(_ids(_read(client, slug))[0])):
        response = _vote(client, reader, slug, option_id)
        assert (response.status_code, response.json()) == (422, {"errors": {"optionId": [INVALID]}})
    assert _read(client, slug, author)["totalVotes"] == 0


# 1.6: engellenen kullanıcı ve hesap silme


def test_user_blocked_by_the_author_can_vote(client, author, reader, slug, record_property):
    record_property("wi", "add-article-polls#1.6")
    first = _ids(_create_poll(client, author, slug))[0]
    assert client.post("/api/profiles/okuyucu/block", headers=author).status_code == 200

    response = _vote(client, reader, slug, first)

    assert response.status_code == 200
    assert response.json()["poll"]["votedOptionId"] == first


def test_poll_is_editable_again_after_every_voter_deletes_the_account(client, author, reader, slug, record_property):
    record_property("wi", "add-article-polls#1.6")
    first, second = _ids(_create_poll(client, author, slug))
    other = _register(client, "baska")
    assert _vote(client, reader, slug, first).status_code == 200
    assert _vote(client, other, slug, second).status_code == 200

    _delete_account(client, reader)

    poll = _read(client, slug, author)
    assert (_percents(poll), poll["totalVotes"]) == ([0, 100], 1)
    assert _put(client, author, slug, question="Yeni?").status_code == 403
    _delete_account(client, other)
    assert _read(client, slug, author)["totalVotes"] == 0
    assert _put(client, author, slug, question="Yeni?").status_code == 200
    assert client.delete(_url(slug), headers=author).status_code == 204


def test_poll_is_gone_with_the_account_of_the_author(client, author, reader, slug, record_property):
    record_property("wi", "add-article-polls#1.6")
    first = _ids(_create_poll(client, author, slug))[0]
    assert _vote(client, reader, slug, first).status_code == 200

    _delete_account(client, author)

    response = client.get(_url(slug), headers=reader)
    assert (response.status_code, response.json()) == (404, ARTICLE_NOT_FOUND)
    exported = client.get("/api/user/export", headers=reader)
    assert exported.status_code == 200
    assert exported.json()["pollVotes"] == []
