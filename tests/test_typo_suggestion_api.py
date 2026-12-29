"""`POST` ve `GET /api/articles/{slug}/suggestions`, `PUT .../suggestions/{id}` ve öneri bildirimleri."""
from datetime import datetime

import pytest

PASSWORD = "jakejake"
ARTICLE_NOT_FOUND = {"errors": {"article": ["not found"]}}
SUGGESTION_NOT_FOUND = {"errors": {"suggestion": ["not found"]}}
FORBIDDEN = {"errors": {"suggestion": ["forbidden"]}}
BLOCKED = {"errors": {"suggestion": ["blocked"]}}
ALREADY_EXISTS = {"errors": {"suggestion": ["already exists"]}}
ALREADY_ANSWERED = {"errors": {"suggestion": ["already answered"]}}
TOO_LONG = "is too long (maximum is 1000 characters)"
BAD_IDENTITY = pytest.mark.parametrize(
    ("headers", "message"),
    [({}, "is missing"), ({"Authorization": "Token abc.def.ghi"}, "is invalid")],
    ids=["no-header", "bad-token"],
)
BAD_IDS = ["other-article", "abc", "0", "-1", "2147483648", "9" * 40]


def _register(client, username):
    user = {"username": username, "email": f"{username}@jake.jake", "password": PASSWORD}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _article(client, headers, title="yazım", **fields):
    article = {"title": title, "description": "d", "body": "Herkez geldi.", **fields}
    response = client.post("/api/articles", headers=headers, json={"article": article})
    assert response.status_code == 201
    return response.json()["article"]["slug"]


def _setup(client):
    """`writer`ın yayımlanmış makalesi, `ali` ve `ayse`: `(headers, slug)`."""
    headers = {name: _register(client, name) for name in ("writer", "ali", "ayse")}
    return headers, _article(client, headers["writer"])


def _post(client, slug, headers=None, payload=None):
    return client.post(f"/api/articles/{slug}/suggestions", headers=headers or {}, json=payload)


def _payload(original="Herkez", correction="Herkes"):
    return {"suggestion": {"original": original, "correction": correction}}


def _send(client, headers, slug, original="Herkez", correction="Herkes"):
    response = _post(client, slug, headers, _payload(original, correction))
    assert response.status_code == 201, response.text
    return response.json()["suggestion"]


def _get(client, slug, headers=None):
    return client.get(f"/api/articles/{slug}/suggestions", headers=headers or {})


def _listed(client, slug, headers):
    response = _get(client, slug, headers)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["suggestionsCount"] == len(body["suggestions"])
    return body["suggestions"]


def _put(client, slug, suggestion_id, headers=None, payload=None):
    url = f"/api/articles/{slug}/suggestions/{suggestion_id}"
    return client.put(url, headers=headers or {}, json=payload)


def _answer(status):
    return {"suggestion": {"status": status}}


def _notifications(client, headers):
    response = client.get("/api/notifications", headers=headers)
    assert response.status_code == 200
    return response.json()


def _block(client, headers, username):
    assert client.post(f"/api/profiles/{username}/block", headers=headers).status_code == 200


# 1.2: gönderme


def test_suggestion_is_created_with_trimmed_texts(client, record_property):
    record_property("wi", "add-typo-suggestions#1.2")
    headers, slug = _setup(client)

    response = _post(client, slug, headers["ali"], _payload("  Herkez geldi.\n", "\tHerkes geldi.  "))

    assert response.status_code == 201
    suggestion = response.json()["suggestion"]
    assert set(suggestion) == {"id", "original", "correction", "status", "createdAt", "sender"}
    assert (suggestion["original"], suggestion["correction"]) == ("Herkez geldi.", "Herkes geldi.")
    assert suggestion["status"] == "pending"
    assert suggestion["sender"] == {"username": "ali", "image": None}
    assert datetime.fromisoformat(suggestion["createdAt"])
    assert _listed(client, slug, headers["writer"]) == [suggestion]


def test_suggestion_is_accepted_when_comments_are_closed_and_sender_blocked_the_author(client, record_property):
    record_property("wi", "add-typo-suggestions#1.2")
    headers, slug = _setup(client)
    assert client.post(f"/api/articles/{slug}/comment-lock", headers=headers["writer"]).status_code == 200
    _block(client, headers["ali"], "writer")

    _send(client, headers["ali"], slug)


@BAD_IDENTITY
@pytest.mark.parametrize("exists", [True, False], ids=["existing", "missing"])
def test_every_endpoint_checks_identity_first(client, record_property, headers, message, exists):
    record_property("wi", "add-typo-suggestions#1.2")
    _, slug = _setup(client)
    slug = slug if exists else "no-such-article"

    for response in (
        _post(client, slug, headers, {}),
        _get(client, slug, headers),
        _put(client, slug, "abc", headers, {}),
    ):
        assert response.status_code == 401
        assert response.json() == {"errors": {"token": [message]}}


def test_missing_draft_and_deleted_articles_are_not_found(client, record_property):
    record_property("wi", "add-typo-suggestions#1.2")
    headers, deleted = _setup(client)
    draft = _article(client, headers["writer"], "taslak", draft=True)
    assert client.delete(f"/api/articles/{deleted}", headers=headers["writer"]).status_code == 204

    for slug in ("no-such-article", draft, deleted):
        for who in ("writer", "ali"):
            for response in (
                _post(client, slug, headers[who], {}),
                _get(client, slug, headers[who]),
                _put(client, slug, "abc", headers[who], {}),
            ):
                assert response.status_code == 404
                assert response.json() == ARTICLE_NOT_FOUND


@pytest.mark.parametrize(
    ("who", "expected"), [("writer", FORBIDDEN), ("ali", BLOCKED)], ids=["own-article", "blocked"]
)
def test_author_and_blocked_user_are_rejected_before_field_validation(client, record_property, who, expected):
    record_property("wi", "add-typo-suggestions#1.2")
    headers, slug = _setup(client)
    _block(client, headers["writer"], "ali")

    for payload in (_payload(), {}):
        response = _post(client, slug, headers[who], payload)

        assert response.status_code == 403
        assert response.json() == expected
    assert _listed(client, slug, headers["writer"]) == []
    assert _notifications(client, headers["writer"])["notificationsCount"] == 0


@pytest.mark.parametrize(
    "payload",
    [
        None,
        {},
        {"suggestion": {}},
        {"suggestion": {"original": None, "correction": None}},
        _payload("", " \n\t "),
    ],
    ids=["no-payload", "empty-payload", "missing", "null", "blank"],
)
def test_blank_fields_are_rejected(client, record_property, payload):
    record_property("wi", "add-typo-suggestions#1.2")
    headers, slug = _setup(client)

    response = _post(client, slug, headers["ali"], payload)

    assert response.status_code == 422
    assert response.json() == {"errors": {"original": ["can't be blank"], "correction": ["can't be blank"]}}
    assert _listed(client, slug, headers["writer"]) == []


@pytest.mark.parametrize("value", [5, True, ["a"], {"a": 1}], ids=["number", "boolean", "list", "object"])
@pytest.mark.parametrize("field", ["original", "correction"])
def test_non_string_field_is_invalid(client, record_property, field, value):
    record_property("wi", "add-typo-suggestions#1.2")
    headers, slug = _setup(client)
    payload = {"suggestion": {"original": "a", "correction": "b", field: value}}

    response = _post(client, slug, headers["ali"], payload)

    assert response.status_code == 422
    assert response.json() == {"errors": {field: ["is invalid"]}}
    assert _listed(client, slug, headers["writer"]) == []


@pytest.mark.parametrize("field", ["original", "correction"])
def test_length_limit_counts_unicode_characters_of_trimmed_text(client, record_property, field):
    record_property("wi", "add-typo-suggestions#1.2")
    headers, slug = _setup(client)
    fields = {"original": "a", "correction": "b"}

    accepted = _post(client, slug, headers["ali"], {"suggestion": {**fields, field: f"  {'😀' * 1000}  "}})
    rejected = _post(client, slug, headers["ali"], {"suggestion": {**fields, field: "ş" * 1001}})

    assert accepted.status_code == 201, accepted.text
    assert accepted.json()["suggestion"][field] == "😀" * 1000
    assert rejected.status_code == 422
    assert rejected.json() == {"errors": {field: [TOO_LONG]}}
    assert len(_listed(client, slug, headers["writer"])) == 1


def test_correction_equal_to_original_after_trimming_is_rejected(client, record_property):
    record_property("wi", "add-typo-suggestions#1.2")
    headers, slug = _setup(client)

    response = _post(client, slug, headers["ali"], _payload("Herkes", " Herkes "))

    assert response.status_code == 422
    assert response.json() == {"errors": {"correction": ["is the same as original"]}}
    assert _listed(client, slug, headers["writer"]) == []


@pytest.mark.parametrize("answer", [None, "fixed", "declined"], ids=["pending", "fixed", "declined"])
def test_repeated_suggestion_is_rejected_even_after_an_answer(client, record_property, answer):
    record_property("wi", "add-typo-suggestions#1.2")
    headers, slug = _setup(client)
    suggestion = _send(client, headers["ali"], slug)
    if answer:
        assert _put(client, slug, suggestion["id"], headers["writer"], _answer(answer)).status_code == 200

    response = _post(client, slug, headers["ali"], _payload(" Herkez ", "Herkes\n"))

    assert response.status_code == 422
    assert response.json() == ALREADY_EXISTS
    assert len(_listed(client, slug, headers["writer"])) == 1
    assert _notifications(client, headers["writer"])["notificationsCount"] == 1


def test_only_the_exact_same_sender_article_and_texts_are_a_repeat(client, record_property):
    record_property("wi", "add-typo-suggestions#1.2")
    headers, slug = _setup(client)
    other = _article(client, headers["writer"], "öteki")
    _send(client, headers["ali"], slug)

    _send(client, headers["ayse"], slug)
    _send(client, headers["ali"], other)
    _send(client, headers["ali"], slug, "herkez", "Herkes")
    _send(client, headers["ali"], slug, "Herkez", "herkes")


# 1.2: listeleme


def test_author_lists_this_articles_suggestions_newest_first(client, record_property):
    record_property("wi", "add-typo-suggestions#1.2")
    headers, slug = _setup(client)
    other = _article(client, headers["writer"], "öteki")
    first = _send(client, headers["ali"], slug)
    second = _send(client, headers["ayse"], slug)
    third = _send(client, headers["ali"], slug, "Yanlız", "Yalnız")
    elsewhere = _send(client, headers["ali"], other)

    assert _listed(client, slug, headers["writer"]) == [third, second, first]
    assert _listed(client, other, headers["writer"]) == [elsewhere]


@pytest.mark.parametrize("who", ["ali", "ayse"], ids=["sender", "stranger"])
def test_non_author_cannot_list(client, record_property, who):
    record_property("wi", "add-typo-suggestions#1.2")
    headers, slug = _setup(client)
    _send(client, headers["ali"], slug)

    response = _get(client, slug, headers[who])

    assert response.status_code == 403
    assert response.json() == FORBIDDEN


def test_article_and_comment_responses_do_not_contain_suggestions(client, record_property):
    record_property("wi", "add-typo-suggestions#1.2")
    headers, slug = _setup(client)
    _send(client, headers["ali"], slug, "gizli-hatali-metin", "gizli-dogru-metin")

    for url in (f"/api/articles/{slug}", f"/api/articles/{slug}/comments", "/api/articles"):
        for viewer in (headers["writer"], headers["ali"], {}):
            response = client.get(url, headers=viewer)

            assert response.status_code == 200
            assert "gizli-" not in response.text


# 1.2: cevaplama


@pytest.mark.parametrize("status", ["fixed", "declined"])
def test_author_answers_without_changing_the_article(client, record_property, status):
    record_property("wi", "add-typo-suggestions#1.2")
    headers, slug = _setup(client)
    suggestion = _send(client, headers["ali"], slug)
    article = client.get(f"/api/articles/{slug}").json()["article"]

    response = _put(client, slug, suggestion["id"], headers["writer"], _answer(status))

    assert response.status_code == 200
    assert response.json() == {"suggestion": {**suggestion, "status": status}}
    assert _listed(client, slug, headers["writer"]) == [{**suggestion, "status": status}]
    after = client.get(f"/api/articles/{slug}").json()["article"]
    assert (after["body"], after["updatedAt"]) == (article["body"], article["updatedAt"])


@pytest.mark.parametrize(("status", "other"), [("fixed", "declined"), ("declined", "fixed")])
def test_answer_is_final(client, record_property, status, other):
    record_property("wi", "add-typo-suggestions#1.2")
    headers, slug = _setup(client)
    suggestion = _send(client, headers["ali"], slug)
    assert _put(client, slug, suggestion["id"], headers["writer"], _answer(status)).status_code == 200

    repeated = _put(client, slug, suggestion["id"], headers["writer"], _answer(status))
    changed = _put(client, slug, suggestion["id"], headers["writer"], _answer(other))

    assert repeated.status_code == 200
    assert repeated.json() == {"suggestion": {**suggestion, "status": status}}
    assert (changed.status_code, changed.json()) == (422, ALREADY_ANSWERED)
    assert _listed(client, slug, headers["writer"]) == [{**suggestion, "status": status}]
    assert _notifications(client, headers["ali"])["notificationsCount"] == 1


@pytest.mark.parametrize("who", ["ali", "ayse"], ids=["sender", "stranger"])
def test_non_author_cannot_answer_and_is_checked_before_id_and_status(client, record_property, who):
    record_property("wi", "add-typo-suggestions#1.2")
    headers, slug = _setup(client)
    suggestion = _send(client, headers["ali"], slug)

    for suggestion_id, payload in ((suggestion["id"], _answer("fixed")), ("abc", _answer("done"))):
        response = _put(client, slug, suggestion_id, headers[who], payload)

        assert response.status_code == 403
        assert response.json() == FORBIDDEN
    assert _listed(client, slug, headers["writer"]) == [suggestion]


@pytest.mark.parametrize("suggestion_id", BAD_IDS)
def test_suggestion_not_in_article_is_not_found_before_status_check(client, record_property, suggestion_id):
    record_property("wi", "add-typo-suggestions#1.2")
    headers, slug = _setup(client)
    suggestion = _send(client, headers["ali"], slug)
    if suggestion_id == "other-article":
        slug, suggestion_id = _article(client, headers["writer"], "öteki"), suggestion["id"]

    for status in ("fixed", "done"):
        response = _put(client, slug, suggestion_id, headers["writer"], _answer(status))

        assert response.status_code == 404
        assert response.json() == SUGGESTION_NOT_FOUND


@pytest.mark.parametrize("status", ["done", "pending", "Fixed", "fixed ", 5, True, ["fixed"]])
def test_invalid_status_is_rejected(client, record_property, status):
    record_property("wi", "add-typo-suggestions#1.2")
    headers, slug = _setup(client)
    suggestion = _send(client, headers["ali"], slug)

    response = _put(client, slug, suggestion["id"], headers["writer"], _answer(status))

    assert response.status_code == 422
    assert response.json() == {"errors": {"status": ["is invalid"]}}
    assert _listed(client, slug, headers["writer"]) == [suggestion]


@pytest.mark.parametrize("payload", [None, {}, {"suggestion": {}}, _answer(None)])
def test_missing_status_is_rejected(client, record_property, payload):
    record_property("wi", "add-typo-suggestions#1.2")
    headers, slug = _setup(client)
    suggestion = _send(client, headers["ali"], slug)

    response = _put(client, slug, suggestion["id"], headers["writer"], payload)

    assert response.status_code == 422
    assert set(response.json()["errors"]) == {"status"}
    assert _listed(client, slug, headers["writer"]) == [suggestion]


# 1.3: bildirimler


def test_author_is_notified_even_with_every_preference_off(client, record_property):
    record_property("wi", "add-typo-suggestions#1.3")
    headers, slug = _setup(client)
    user = client.get("/api/user", headers=headers["writer"]).json()["user"]
    off = dict.fromkeys(user["notificationPreferences"], False)
    changed = client.put("/api/user", headers=headers["writer"], json={"user": {"notificationPreferences": off}})
    assert changed.status_code == 200

    _send(client, headers["ali"], slug)

    body = _notifications(client, headers["writer"])
    assert (body["notificationsCount"], body["unreadCount"]) == (1, 1)
    [notification] = body["notifications"]
    assert notification["type"] == "suggestion"
    assert notification["actor"]["username"] == "ali"
    assert notification["article"] == {"slug": slug, "title": "yazım"}
    assert notification["read"] is False
    assert _notifications(client, headers["ali"])["notificationsCount"] == 0


def test_sender_is_notified_of_each_answer_with_the_original_text(client, record_property):
    record_property("wi", "add-typo-suggestions#1.3")
    headers, slug = _setup(client)
    first = _send(client, headers["ali"], slug)
    second = _send(client, headers["ali"], slug, "Yanlız", "Yalnız")
    for suggestion, status in ((first, "fixed"), (second, "declined")):
        assert _put(client, slug, suggestion["id"], headers["writer"], _answer(status)).status_code == 200

    notifications = _notifications(client, headers["ali"])["notifications"]

    assert [item["type"] for item in notifications] == ["suggestion_declined", "suggestion_fixed"]
    assert [item["actor"]["username"] for item in notifications] == ["writer"] * 2
    assert [item["article"] for item in notifications] == [{"slug": slug, "title": "yazım"}] * 2
    assert [item["suggestion"] for item in notifications] == [{"original": "Yanlız"}, {"original": "Herkez"}]
    assert _notifications(client, headers["ayse"])["notificationsCount"] == 0


def test_no_answer_notification_when_sender_blocked_the_author(client, record_property):
    record_property("wi", "add-typo-suggestions#1.3")
    headers, slug = _setup(client)
    suggestion = _send(client, headers["ali"], slug)
    _block(client, headers["ali"], "writer")

    response = _put(client, slug, suggestion["id"], headers["writer"], _answer("fixed"))

    assert response.status_code == 200
    assert response.json()["suggestion"]["status"] == "fixed"
    assert _notifications(client, headers["ali"])["notificationsCount"] == 0


def test_deleting_the_sender_account_removes_suggestions_and_notifications(client, record_property):
    record_property("wi", "add-typo-suggestions#1.3")
    headers, slug = _setup(client)
    _send(client, headers["ali"], slug)
    kept = _send(client, headers["ayse"], slug)

    response = client.request("DELETE", "/api/user", headers=headers["ali"], json={"user": {"password": PASSWORD}})

    assert response.status_code == 204
    assert _listed(client, slug, headers["writer"]) == [kept]
    notifications = _notifications(client, headers["writer"])["notifications"]
    assert [item["actor"]["username"] for item in notifications] == ["ayse"]


def test_restored_article_keeps_answered_suggestions(client, record_property):
    record_property("wi", "add-typo-suggestions#1.2")
    headers, slug = _setup(client)
    suggestion = _send(client, headers["ali"], slug)
    assert _put(client, slug, suggestion["id"], headers["writer"], _answer("declined")).status_code == 200
    assert client.delete(f"/api/articles/{slug}", headers=headers["writer"]).status_code == 204

    hidden = _get(client, slug, headers["writer"])
    restored = client.post(f"/api/user/deleted-articles/{slug}/restore", headers=headers["writer"])

    assert (hidden.status_code, hidden.json()) == (404, ARTICLE_NOT_FOUND)
    assert restored.status_code == 200
    assert _listed(client, slug, headers["writer"]) == [{**suggestion, "status": "declined"}]


def test_permanently_deleted_article_removes_its_suggestion_notifications(client, record_property):
    record_property("wi", "add-typo-suggestions#1.3")
    headers, slug = _setup(client)
    suggestion = _send(client, headers["ali"], slug)
    assert _put(client, slug, suggestion["id"], headers["writer"], _answer("fixed")).status_code == 200
    assert client.delete(f"/api/articles/{slug}", headers=headers["writer"]).status_code == 204

    response = client.delete(f"/api/user/deleted-articles/{slug}", headers=headers["writer"])

    assert response.status_code == 204
    for who in ("writer", "ali"):
        assert _notifications(client, headers[who])["notificationsCount"] == 0
