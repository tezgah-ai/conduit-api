"""`POST` ve `DELETE /api/articles/{slug}/comments/{id}/reports`, `GET /api/articles/{slug}/comment-reports`, `reported` alanı."""
import pytest
from sqlalchemy import event, func, select

PASSWORD = "jakejake"
ARTICLE_NOT_FOUND = {"errors": {"article": ["not found"]}}
COMMENT_NOT_FOUND = {"errors": {"comment": ["not found"]}}
FORBIDDEN = {"errors": {"comment": ["forbidden"]}}
ALREADY_EXISTS = {"errors": {"report": ["already exists"]}}
BAD_IDENTITY = pytest.mark.parametrize(
    ("headers", "message"),
    [({}, "is missing"), ({"Authorization": "Token abc.def.ghi"}, "is invalid")],
    ids=["no-header", "bad-token"],
)
BAD_COMMENT_IDS = ["other-article", "abc", "0", "-1", "2147483648", "9" * 40]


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


def _comment(client, headers, slug, body="yorum"):
    response = client.post(f"/api/articles/{slug}/comments", headers=headers, json={"comment": {"body": body}})
    assert response.status_code == 201
    return response.json()["comment"]


def _reply(client, headers, slug, comment_id):
    url = f"/api/articles/{slug}/comments/{comment_id}/replies"
    response = client.post(url, headers=headers, json={"comment": {"body": "cevap"}})
    assert response.status_code == 201
    return response.json()["comment"]


def _list(client, slug, headers=None):
    response = client.get(f"/api/articles/{slug}/comments", headers=headers or {})
    assert response.status_code == 200
    return response.json()["comments"]


def _post(client, slug, comment_id, headers=None, payload=None):
    url = f"/api/articles/{slug}/comments/{comment_id}/reports"
    return client.post(url, headers=headers or {}, json=payload)


def _report(client, headers, slug, comment_id, reason="insult"):
    response = _post(client, slug, comment_id, headers, {"report": {"reason": reason}})
    assert response.status_code == 201, response.text
    assert response.json() == {"report": {"reason": reason}}


def _close(client, slug, comment_id, headers=None):
    return client.delete(f"/api/articles/{slug}/comments/{comment_id}/reports", headers=headers or {})


def _get_reports(client, slug, headers=None):
    return client.get(f"/api/articles/{slug}/comment-reports", headers=headers or {})


def _reports(client, slug, headers):
    response = _get_reports(client, slug, headers)
    assert response.status_code == 200, response.text
    return response.json()["reports"]


def _setup(client):
    """`writer`ın makalesinde `ali`nin yorumu, `veli` ve `ayse`: `(headers, slug, yorum)`."""
    headers = {name: _register(client, name) for name in ("writer", "ali", "veli", "ayse")}
    slug = _article(client, headers["writer"])
    return headers, slug, _comment(client, headers["ali"], slug)


# 1.2: şikâyet etme


@pytest.mark.parametrize("reason", ["insult", "harassment", "spam", "other"])
def test_report_is_created_with_each_valid_reason(client, record_property, reason):
    record_property("wi", "add-comment-reports#1.2")
    headers, slug, comment = _setup(client)

    response = _post(client, slug, comment["id"], headers["veli"], {"report": {"reason": reason}})

    assert response.status_code == 201
    assert response.json() == {"report": {"reason": reason}}
    assert _reports(client, slug, headers["writer"]) == [{"commentId": comment["id"], "reasons": {reason: 1}}]


@pytest.mark.parametrize("reason", ["insult", "spam"], ids=["same-reason", "other-reason"])
def test_second_report_of_same_comment_is_rejected(client, record_property, reason):
    record_property("wi", "add-comment-reports#1.2")
    headers, slug, comment = _setup(client)
    _report(client, headers["veli"], slug, comment["id"])

    response = _post(client, slug, comment["id"], headers["veli"], {"report": {"reason": reason}})

    assert response.status_code == 422
    assert response.json() == ALREADY_EXISTS
    assert _reports(client, slug, headers["writer"]) == [{"commentId": comment["id"], "reasons": {"insult": 1}}]


@pytest.mark.parametrize(
    ("payload", "message"),
    [
        (None, "can't be blank"),
        ({}, "can't be blank"),
        ({"report": {}}, "can't be blank"),
        ({"report": {"reason": None}}, "can't be blank"),
        ({"report": {"reason": ""}}, "can't be blank"),
        ({"report": {"reason": "  "}}, "is invalid"),
        ({"report": {"reason": "Insult"}}, "is invalid"),
        ({"report": {"reason": "spam "}}, "is invalid"),
        ({"report": {"reason": 5}}, "is invalid"),
        ({"report": {"reason": True}}, "is invalid"),
        ({"report": {"reason": ["spam"]}}, "is invalid"),
        ({"report": {"reason": {"spam": 1}}}, "is invalid"),
    ],
    ids=[
        "no-payload",
        "empty-payload",
        "missing",
        "null",
        "empty",
        "spaces",
        "capitalized",
        "trailing-space",
        "number",
        "boolean",
        "list",
        "object",
    ],
)
def test_report_with_invalid_reason_saves_nothing(client, record_property, payload, message):
    record_property("wi", "add-comment-reports#1.2")
    headers, slug, comment = _setup(client)

    response = _post(client, slug, comment["id"], headers["veli"], payload)

    assert response.status_code == 422
    assert response.json() == {"errors": {"reason": [message]}}
    assert _reports(client, slug, headers["writer"]) == []


@BAD_IDENTITY
@pytest.mark.parametrize("exists", [True, False], ids=["existing", "missing"])
def test_report_checks_identity_first(client, record_property, headers, message, exists):
    record_property("wi", "add-comment-reports#1.2")
    _, slug, comment = _setup(client)

    response = _post(client, slug if exists else "no-such-article", comment["id"], headers, {})

    assert response.status_code == 401
    assert response.json() == {"errors": {"token": [message]}}


def test_report_on_missing_article_or_draft_is_not_found(client, record_property):
    record_property("wi", "add-comment-reports#1.2")
    headers, _, comment = _setup(client)
    draft = _article(client, headers["writer"], "taslak", draft=True)

    for slug in ("no-such-article", draft):
        response = _post(client, slug, comment["id"], headers["writer"], {})

        assert response.status_code == 404
        assert response.json() == ARTICLE_NOT_FOUND


@pytest.mark.parametrize("comment_id", BAD_COMMENT_IDS)
def test_report_of_comment_not_in_article_is_not_found(client, record_property, comment_id):
    record_property("wi", "add-comment-reports#1.2")
    headers, slug, comment = _setup(client)
    if comment_id == "other-article":
        slug, comment_id = _article(client, headers["writer"], "öteki"), comment["id"]

    response = _post(client, slug, comment_id, headers["veli"], {})

    assert response.status_code == 404
    assert response.json() == COMMENT_NOT_FOUND


@pytest.mark.parametrize("who", ["ali", "writer"], ids=["comment-owner", "article-author"])
def test_owner_and_article_author_cannot_report_and_are_checked_before_reason(client, record_property, who):
    record_property("wi", "add-comment-reports#1.2")
    headers, slug, comment = _setup(client)

    for payload in ({"report": {"reason": "insult"}}, {}):
        response = _post(client, slug, comment["id"], headers[who], payload)

        assert response.status_code == 403
        assert response.json() == FORBIDDEN
    assert _reports(client, slug, headers["writer"]) == []


def test_hidden_comment_is_checked_for_visibility_before_ownership(client, record_property):
    record_property("wi", "add-comment-reports#1.2")
    headers, slug, comment = _setup(client)
    hidden = client.post(f"/api/articles/{slug}/comments/{comment['id']}/hide", headers=headers["writer"])
    assert hidden.status_code == 200

    stranger = _post(client, slug, comment["id"], headers["veli"], {})
    owner = _post(client, slug, comment["id"], headers["ali"], {})
    author = _post(client, slug, comment["id"], headers["writer"], {})

    assert (stranger.status_code, stranger.json()) == (404, COMMENT_NOT_FOUND)
    assert (owner.status_code, owner.json()) == (403, FORBIDDEN)
    assert (author.status_code, author.json()) == (403, FORBIDDEN)


def test_reply_can_be_reported_on_closed_article_by_blocked_user(client, record_property):
    record_property("wi", "add-comment-reports#1.2")
    headers, slug, comment = _setup(client)
    reply = _reply(client, headers["ayse"], slug, comment["id"])
    assert client.post(f"/api/articles/{slug}/comment-lock", headers=headers["writer"]).status_code == 200
    assert client.post("/api/profiles/veli/block", headers=headers["writer"]).status_code == 200

    _report(client, headers["veli"], slug, reply["id"], "other")

    assert _reports(client, slug, headers["writer"]) == [{"commentId": reply["id"], "reasons": {"other": 1}}]


# 1.3: listeleme ve kapatma


def test_report_list_counts_reasons_in_comment_order_without_reporters(client, record_property):
    record_property("wi", "add-comment-reports#1.3")
    headers, slug, first = _setup(client)
    second = _comment(client, headers["ali"], slug)
    _comment(client, headers["ali"], slug, "şikâyetsiz")
    headers["fatma"] = _register(client, "fatma")
    _report(client, headers["veli"], slug, second["id"], "other")
    _report(client, headers["veli"], slug, first["id"], "insult")
    _report(client, headers["ayse"], slug, first["id"], "insult")
    _report(client, headers["fatma"], slug, first["id"], "spam")

    response = _get_reports(client, slug, headers["writer"])

    assert response.status_code == 200
    assert response.json() == {
        "reports": [
            {"commentId": first["id"], "reasons": {"insult": 2, "spam": 1}},
            {"commentId": second["id"], "reasons": {"other": 1}},
        ]
    }
    for name in ("veli", "ayse", "fatma"):
        assert name not in response.text


def test_report_list_has_only_this_articles_comments(client, record_property):
    record_property("wi", "add-comment-reports#1.3")
    headers, slug, comment = _setup(client)
    other = _article(client, headers["writer"], "öteki")
    other_comment = _comment(client, headers["ali"], other)
    _report(client, headers["veli"], slug, comment["id"])

    assert _reports(client, other, headers["writer"]) == []

    _report(client, headers["veli"], other, other_comment["id"], "spam")
    assert _reports(client, slug, headers["writer"]) == [{"commentId": comment["id"], "reasons": {"insult": 1}}]


def test_close_marks_reports_closed_without_deleting_them_or_the_comment(client, connection, record_property):
    record_property("wi", "add-comment-reports#1.3")
    from conduit.models.comment_report import CommentReport

    headers, slug, comment = _setup(client)
    kept = _comment(client, headers["ali"], slug)
    _report(client, headers["veli"], slug, comment["id"])
    _report(client, headers["ayse"], slug, comment["id"], "spam")
    _report(client, headers["veli"], slug, kept["id"])

    first = _close(client, slug, comment["id"], headers["writer"])
    again = _close(client, slug, comment["id"], headers["writer"])

    assert [first.status_code, again.status_code] == [204, 204]
    assert _reports(client, slug, headers["writer"]) == [{"commentId": kept["id"], "reasons": {"insult": 1}}]
    listed = {item["id"]: item["hidden"] for item in _list(client, slug)}
    assert listed == {comment["id"]: False, kept["id"]: False}
    count = select(func.count()).select_from(CommentReport)
    assert connection.execute(count).scalar_one() == 3
    assert connection.execute(count.where(CommentReport.closed.is_(True))).scalar_one() == 2


def test_close_of_comment_without_reports_succeeds(client, record_property):
    record_property("wi", "add-comment-reports#1.3")
    headers, slug, comment = _setup(client)

    assert _close(client, slug, comment["id"], headers["writer"]).status_code == 204


def test_closed_reporter_cannot_report_again_and_new_reports_are_counted_alone(client, record_property):
    record_property("wi", "add-comment-reports#1.3")
    headers, slug, comment = _setup(client)
    _report(client, headers["veli"], slug, comment["id"])
    assert _close(client, slug, comment["id"], headers["writer"]).status_code == 204

    again = _post(client, slug, comment["id"], headers["veli"], {"report": {"reason": "spam"}})
    _report(client, headers["ayse"], slug, comment["id"], "spam")

    assert (again.status_code, again.json()) == (422, ALREADY_EXISTS)
    assert _reports(client, slug, headers["writer"]) == [{"commentId": comment["id"], "reasons": {"spam": 1}}]


@BAD_IDENTITY
@pytest.mark.parametrize("exists", [True, False], ids=["existing", "missing"])
def test_list_and_close_check_identity_first(client, record_property, headers, message, exists):
    record_property("wi", "add-comment-reports#1.3")
    _, slug, comment = _setup(client)
    slug = slug if exists else "no-such-article"

    for response in (_get_reports(client, slug, headers), _close(client, slug, comment["id"], headers)):
        assert response.status_code == 401
        assert response.json() == {"errors": {"token": [message]}}


def test_list_and_close_on_missing_article_or_draft_are_not_found(client, record_property):
    record_property("wi", "add-comment-reports#1.3")
    headers, _, comment = _setup(client)
    draft = _article(client, headers["writer"], "taslak", draft=True)

    for slug in ("no-such-article", draft):
        for who in ("writer", "veli"):
            for response in (
                _get_reports(client, slug, headers[who]),
                _close(client, slug, comment["id"], headers[who]),
            ):
                assert response.status_code == 404
                assert response.json() == ARTICLE_NOT_FOUND


@pytest.mark.parametrize("who", ["writer", "veli"], ids=["article-author", "stranger"])
@pytest.mark.parametrize("comment_id", BAD_COMMENT_IDS)
def test_close_of_comment_not_in_article_is_not_found_before_authorship(client, record_property, comment_id, who):
    record_property("wi", "add-comment-reports#1.3")
    headers, slug, comment = _setup(client)
    if comment_id == "other-article":
        slug, comment_id = _article(client, headers["writer"], "öteki"), comment["id"]

    response = _close(client, slug, comment_id, headers[who])

    assert response.status_code == 404
    assert response.json() == COMMENT_NOT_FOUND


@pytest.mark.parametrize("who", ["ali", "veli", "ayse"], ids=["comment-owner", "reporter", "stranger"])
def test_only_article_author_can_list_and_close(client, record_property, who):
    record_property("wi", "add-comment-reports#1.3")
    headers, slug, comment = _setup(client)
    _report(client, headers["veli"], slug, comment["id"])

    for response in (_get_reports(client, slug, headers[who]), _close(client, slug, comment["id"], headers[who])):
        assert response.status_code == 403
        assert response.json() == FORBIDDEN
    assert _reports(client, slug, headers["writer"]) == [{"commentId": comment["id"], "reasons": {"insult": 1}}]


def test_edit_and_hide_keep_open_reports(client, record_property):
    record_property("wi", "add-comment-reports#1.3")
    headers, slug, comment = _setup(client)
    url = f"/api/articles/{slug}/comments/{comment['id']}"
    _report(client, headers["veli"], slug, comment["id"])

    edited = client.put(url, headers=headers["ali"], json={"comment": {"body": "yeni"}})
    hidden = client.post(f"{url}/hide", headers=headers["writer"])

    assert [edited.status_code, hidden.status_code] == [200, 200]
    assert _reports(client, slug, headers["writer"]) == [{"commentId": comment["id"], "reasons": {"insult": 1}}]


# 1.4: `reported` alanı


def test_new_comment_and_reply_are_not_reported(client, record_property):
    record_property("wi", "add-comment-reports#1.4")
    headers, slug, comment = _setup(client)

    reply = _reply(client, headers["veli"], slug, comment["id"])

    assert comment["reported"] is False
    assert reply["reported"] is False


def test_reported_is_true_only_for_the_reporter_even_after_close(client, record_property):
    record_property("wi", "add-comment-reports#1.4")
    headers, slug, comment = _setup(client)
    other = _comment(client, headers["ali"], slug)
    _report(client, headers["veli"], slug, comment["id"])

    def flags(who):
        return {item["id"]: item["reported"] for item in _list(client, slug, headers.get(who))}

    def check():
        assert flags("veli") == {comment["id"]: True, other["id"]: False}
        for who in ("ali", "ayse", "writer", None):
            assert flags(who) == {comment["id"]: False, other["id"]: False}

    check()
    assert _close(client, slug, comment["id"], headers["writer"]).status_code == 204
    check()


def test_edit_hide_and_like_responses_have_reported_of_the_viewer(client, record_property):
    record_property("wi", "add-comment-reports#1.4")
    headers, slug, comment = _setup(client)
    url = f"/api/articles/{slug}/comments/{comment['id']}"
    _report(client, headers["veli"], slug, comment["id"])

    liked = client.post(f"{url}/like", headers=headers["veli"])
    unliked = client.delete(f"{url}/like", headers=headers["veli"])
    stranger = client.post(f"{url}/like", headers=headers["ayse"])
    edited = client.put(url, headers=headers["ali"], json={"comment": {"body": "yeni"}})
    hidden = client.post(f"{url}/hide", headers=headers["writer"])
    shown = client.delete(f"{url}/hide", headers=headers["writer"])

    responses = (liked, unliked, stranger, edited, hidden, shown)
    assert [response.status_code for response in responses] == [200] * 6
    assert [response.json()["comment"]["reported"] for response in responses] == [True, True] + [False] * 4


@pytest.mark.parametrize("viewer", [None, "veli"], ids=["anonymous", "signed-in"])
def test_list_query_count_does_not_grow_with_reported_comments(client, connection, record_property, viewer):
    record_property("wi", "add-comment-reports#1.4")
    headers, slug, comment = _setup(client)
    _report(client, headers["veli"], slug, comment["id"])

    def measure():
        statements = []

        def count(conn, cursor, statement, parameters, context, executemany):
            statements.append(statement)

        event.listen(connection, "before_cursor_execute", count)
        try:
            listed = _list(client, slug, headers.get(viewer))
        finally:
            event.remove(connection, "before_cursor_execute", count)
        return len(statements), [item["reported"] for item in listed]

    one_count, one = measure()
    for _ in range(4):
        added = _comment(client, headers["ali"], slug)
        _report(client, headers["veli"], slug, added["id"])

    many_count, many = measure()

    assert one == [viewer == "veli"]
    assert many == [viewer == "veli"] * 5
    assert many_count <= one_count


# 1.6: çöp kutusundaki makale


def test_trashed_article_rejects_reports_and_restore_lists_open_reports_again(client, record_property):
    record_property("wi", "add-comment-reports#1.6")
    headers, slug, comment = _setup(client)
    closed = _comment(client, headers["ali"], slug)
    _report(client, headers["veli"], slug, comment["id"])
    _report(client, headers["veli"], slug, closed["id"])
    assert _close(client, slug, closed["id"], headers["writer"]).status_code == 204
    assert client.delete(f"/api/articles/{slug}", headers=headers["writer"]).status_code == 204

    for response in (
        _post(client, slug, comment["id"], headers["ayse"], {"report": {"reason": "spam"}}),
        _get_reports(client, slug, headers["writer"]),
        _close(client, slug, comment["id"], headers["writer"]),
    ):
        assert response.status_code == 404
        assert response.json() == ARTICLE_NOT_FOUND

    restored = client.post(f"/api/user/deleted-articles/{slug}/restore", headers=headers["writer"])
    assert restored.status_code == 200
    assert _reports(client, slug, headers["writer"]) == [{"commentId": comment["id"], "reasons": {"insult": 1}}]
