"""`/api/questions` endpoint'leri."""
from datetime import UTC, datetime

import pytest
from sqlalchemy import update

PASSWORD = "jakejake"
NOT_FOUND = {"errors": {"question": ["not found"]}}
PROFILE_NOT_FOUND = {"errors": {"profile": ["not found"]}}
BLOCKED = {"errors": {"question": ["blocked"]}}
NOT_ACCEPTED = {"errors": {"question": ["not accepted"]}}
PENDING = {"errors": {"question": ["already pending"]}}
SELF = {"errors": {"question": ["cannot ask yourself"]}}
BLANK = "can't be blank"
INVALID = "is invalid"
MISSING = object()


def _register(client, username):
    user = {"username": username, "email": f"{username}@jake.jake", "password": PASSWORD}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


@pytest.fixture
def people(client):
    return {name: _register(client, name) for name in ("ali", "veli", "ayse")}


def _question(author=MISSING, body=MISSING):
    fields = {"author": author, "body": body}
    return {"question": {name: value for name, value in fields.items() if value is not MISSING}}


def _ask(client, headers, author="ali", body="soru"):
    return client.post("/api/questions", headers=headers, json=_question(author, body))


def _asked(client, headers, author="ali", body="soru"):
    response = _ask(client, headers, author, body)
    assert response.status_code == 201
    return response.json()["question"]["id"]


def _answer(client, headers, question_id, answer="cevap"):
    fields = {} if answer is MISSING else {"answer": answer}
    return client.put(f"/api/questions/{question_id}", headers=headers, json={"question": fields})


def _delete(client, headers, question_id):
    return client.delete(f"/api/questions/{question_id}", headers=headers)


def _pending(client, headers, **params):
    response = client.get("/api/questions/pending", headers=headers, params=params)
    assert response.status_code == 200
    return response.json()


def _answered(client, author="ali", **params):
    response = client.get("/api/questions", params={"author": author, **params})
    assert response.status_code == 200
    return response.json()


def _bodies(page):
    return [item["body"] for item in page["questions"]]


def _set_time(connection, question_id, column, day):
    """Sıralama testleri gerçek saate bağlı kalmasın diye zamanı elle yazar."""
    from conduit.models.question import Question

    moment = datetime(2001, 1, day, tzinfo=UTC)
    connection.execute(update(Question).where(Question.id == question_id).values({column: moment}))


def test_question_is_saved_trimmed_and_listed_only_for_its_author(client, people, record_property):
    record_property("wi", "add-author-questions#1.3")

    response = _ask(client, people["veli"], body="  Hangi editör?\nNeden?  ")

    assert response.status_code == 201
    question = response.json()["question"]
    assert set(question) == {"id", "body", "createdAt"}
    assert question["body"] == "Hangi editör?\nNeden?"
    assert type(question["id"]) is int
    assert datetime.fromisoformat(question["createdAt"]).tzinfo is not None
    pending = _pending(client, people["ali"])
    assert pending["questionsCount"] == 1
    item = pending["questions"][0]
    assert item["id"] == question["id"]
    assert item["body"] == question["body"]
    assert item["asker"]["username"] == "veli"
    for name in ("veli", "ayse"):
        assert _pending(client, people[name]) == {"questions": [], "questionsCount": 0}
    assert _answered(client) == {"questions": [], "questionsCount": 0}


@pytest.mark.parametrize(
    ("body", "error"),
    [
        (MISSING, BLANK),
        (None, BLANK),
        ("", BLANK),
        ("  \n ", BLANK),
        (5, INVALID),
        (True, INVALID),
        (["soru"], INVALID),
        ("a" * 281, "is too long (maximum is 280 characters)"),
    ],
)
def test_invalid_body_is_rejected_and_saves_nothing(client, people, record_property, body, error):
    record_property("wi", "add-author-questions#1.3")

    response = _ask(client, people["veli"], body=body)

    assert response.status_code == 422
    assert response.json() == {"errors": {"body": [error]}}
    assert _pending(client, people["ali"])["questionsCount"] == 0


@pytest.mark.parametrize("body", ["  " + "a" * 280 + "  ", "😀" * 280], ids=["padded", "emoji"])
def test_body_of_280_characters_after_trimming_is_accepted(client, people, record_property, body):
    record_property("wi", "add-author-questions#1.3")

    response = _ask(client, people["veli"], body=body)

    assert response.status_code == 201
    assert response.json()["question"]["body"] == body.strip()


@pytest.mark.parametrize(("author", "error"), [(MISSING, BLANK), (None, BLANK), ("", BLANK), (5, INVALID)])
def test_author_field_is_checked_before_body(client, people, record_property, author, error):
    record_property("wi", "add-author-questions#1.3")

    response = _ask(client, people["veli"], author=author, body="")

    assert response.status_code == 422
    assert response.json() == {"errors": {"author": [error]}}


@pytest.mark.parametrize("payload", [None, {}, {"question": "soru"}, []])
def test_request_without_question_object_reports_missing_author(client, people, record_property, payload):
    record_property("wi", "add-author-questions#1.3")

    response = client.post("/api/questions", headers=people["veli"], json=payload)

    assert response.status_code == 422
    assert response.json() == {"errors": {"author": [BLANK]}}


def test_unknown_author_is_checked_before_body(client, people, record_property):
    record_property("wi", "add-author-questions#1.3")

    response = _ask(client, people["veli"], author="nobody", body="")

    assert response.status_code == 404
    assert response.json() == PROFILE_NOT_FOUND


def test_asking_yourself_is_checked_before_preference_and_body(client, people, record_property):
    record_property("wi", "add-author-questions#1.3")
    off = {"user": {"acceptsQuestions": False}}
    assert client.put("/api/user", headers=people["veli"], json=off).status_code == 200

    response = _ask(client, people["veli"], author="veli", body="")

    assert response.status_code == 422
    assert response.json() == SELF


@pytest.mark.parametrize(("blocker", "blocked"), [("ali", "veli"), ("veli", "ali")])
def test_block_is_checked_before_preference_body_and_pending(client, people, record_property, blocker, blocked):
    record_property("wi", "add-author-questions#1.3")
    _asked(client, people["veli"])
    assert client.post(f"/api/profiles/{blocked}/block", headers=people[blocker]).status_code == 200
    off = {"user": {"acceptsQuestions": False}}
    assert client.put("/api/user", headers=people["ali"], json=off).status_code == 200

    for body in ("yeni", ""):
        response = _ask(client, people["veli"], body=body)
        assert response.status_code == 403
        assert response.json() == BLOCKED


def test_closed_questions_are_checked_before_body_and_pending(client, people, record_property):
    record_property("wi", "add-author-questions#1.3")
    first = _asked(client, people["veli"])
    off = {"user": {"acceptsQuestions": False}}
    assert client.put("/api/user", headers=people["ali"], json=off).status_code == 200

    for name, body in (("veli", "yeni"), ("veli", ""), ("ayse", "yeni")):
        response = _ask(client, people[name], body=body)
        assert response.status_code == 403
        assert response.json() == NOT_ACCEPTED

    # Eski soru durur, cevaplanır, listelenir ve silinir.
    assert _pending(client, people["ali"])["questionsCount"] == 1
    assert _answer(client, people["ali"], first).status_code == 200
    assert _answered(client)["questionsCount"] == 1
    assert _delete(client, people["ali"], first).status_code == 204


def test_body_is_checked_before_pending_question(client, people, record_property):
    record_property("wi", "add-author-questions#1.3")
    _asked(client, people["veli"])

    response = _ask(client, people["veli"], body="")

    assert response.status_code == 422
    assert response.json() == {"errors": {"body": [BLANK]}}


@pytest.mark.parametrize("release", ["answer", "delete"])
def test_one_pending_question_per_asker_and_author(client, people, record_property, release):
    record_property("wi", "add-author-questions#1.3")
    first = _asked(client, people["veli"])

    refused = _ask(client, people["veli"], body="ikinci")

    assert refused.status_code == 422
    assert refused.json() == PENDING
    # Sınır yalnızca aynı soran ve yazar içindir.
    assert _ask(client, people["ayse"]).status_code == 201
    assert _ask(client, people["veli"], author="ayse").status_code == 201
    if release == "answer":
        assert _answer(client, people["ali"], first).status_code == 200
    else:
        assert _delete(client, people["ali"], first).status_code == 204
    assert _ask(client, people["veli"], body="ikinci").status_code == 201


def test_answer_is_saved_trimmed_and_public(client, people, record_property):
    record_property("wi", "add-author-questions#1.3")
    question_id = _asked(client, people["veli"])

    response = _answer(client, people["ali"], question_id, "  Vim.\nHer zaman.  ")

    assert response.status_code == 200
    page = _answered(client)
    assert page["questionsCount"] == 1
    item = page["questions"][0]
    assert set(item) == {"id", "asker", "body", "answer", "createdAt", "answeredAt"}
    assert item["id"] == question_id
    assert item["asker"]["username"] == "veli"
    assert item["body"] == "soru"
    assert item["answer"] == "Vim.\nHer zaman."
    assert datetime.fromisoformat(item["createdAt"]).tzinfo is not None
    assert datetime.fromisoformat(item["answeredAt"]).tzinfo is not None
    assert _pending(client, people["ali"]) == {"questions": [], "questionsCount": 0}


@pytest.mark.parametrize(
    ("answer", "error"),
    [
        (MISSING, BLANK),
        (None, BLANK),
        ("", BLANK),
        ("  \n ", BLANK),
        (5, INVALID),
        (["cevap"], INVALID),
        ("a" * 1001, "is too long (maximum is 1000 characters)"),
    ],
)
def test_invalid_answer_is_rejected_and_question_stays_pending(client, people, record_property, answer, error):
    record_property("wi", "add-author-questions#1.3")
    question_id = _asked(client, people["veli"])

    response = _answer(client, people["ali"], question_id, answer)

    assert response.status_code == 422
    assert response.json() == {"errors": {"answer": [error]}}
    assert _pending(client, people["ali"])["questionsCount"] == 1
    assert _answered(client)["questionsCount"] == 0


def test_answer_of_1000_characters_after_trimming_is_accepted(client, people, record_property):
    record_property("wi", "add-author-questions#1.3")
    question_id = _asked(client, people["veli"])

    response = _answer(client, people["ali"], question_id, "  " + "a" * 1000 + "  ")

    assert response.status_code == 200
    assert _answered(client)["questions"][0]["answer"] == "a" * 1000


def test_second_answer_is_rejected(client, people, record_property):
    record_property("wi", "add-author-questions#1.3")
    question_id = _asked(client, people["veli"])
    assert _answer(client, people["ali"], question_id, "ilk").status_code == 200

    response = _answer(client, people["ali"], question_id, "ikinci")

    assert response.status_code == 422
    assert response.json() == {"errors": {"question": ["already answered"]}}
    assert _answered(client)["questions"][0]["answer"] == "ilk"


@pytest.mark.parametrize("answered", [False, True], ids=["pending", "answered"])
def test_author_deletes_question(client, people, record_property, answered):
    record_property("wi", "add-author-questions#1.3")
    question_id = _asked(client, people["veli"])
    if answered:
        assert _answer(client, people["ali"], question_id).status_code == 200

    response = _delete(client, people["ali"], question_id)

    assert response.status_code == 204
    assert response.content == b""
    assert _pending(client, people["ali"])["questionsCount"] == 0
    assert _answered(client)["questionsCount"] == 0
    again = _delete(client, people["ali"], question_id)
    assert again.status_code == 404
    assert again.json() == NOT_FOUND


@pytest.mark.parametrize("name", ["veli", "ayse"], ids=["asker", "stranger"])
def test_only_the_author_can_answer_or_delete(client, people, record_property, name):
    record_property("wi", "add-author-questions#1.3")
    question_id = _asked(client, people["veli"])

    responses = [
        _answer(client, people[name], question_id),
        _answer(client, people[name], question_id, ""),
        _delete(client, people[name], question_id),
    ]

    for response in responses:
        assert response.status_code == 404
        assert response.json() == NOT_FOUND
    assert _pending(client, people["ali"])["questionsCount"] == 1


@pytest.mark.parametrize("question_id", ["999999999", "abc", "99999999999999999999"])
def test_unknown_question_id_is_not_found(client, people, record_property, question_id):
    record_property("wi", "add-author-questions#1.3")

    for response in (_answer(client, people["ali"], question_id), _delete(client, people["ali"], question_id)):
        assert response.status_code == 404
        assert response.json() == NOT_FOUND


@pytest.mark.parametrize(
    ("headers", "message"),
    [({}, "is missing"), ({"Authorization": "Token abc.def.ghi"}, "is invalid")],
    ids=["no-header", "bad-token"],
)
def test_session_is_checked_first(client, people, record_property, headers, message):
    record_property("wi", "add-author-questions#1.3")
    question_id = _asked(client, people["veli"])

    responses = [
        client.post("/api/questions", headers=headers, json={}),
        client.get("/api/questions/pending?limit=-1", headers=headers),
        _answer(client, headers, question_id, ""),
        _delete(client, headers, question_id),
    ]

    for response in responses:
        assert response.status_code == 401
        assert response.json() == {"errors": {"token": [message]}}
    assert _pending(client, people["ali"])["questionsCount"] == 1


def test_unknown_user_has_no_question_list(client, record_property):
    record_property("wi", "add-author-questions#1.3")

    response = client.get("/api/questions", params={"author": "nobody"})

    assert response.status_code == 404
    assert response.json() == PROFILE_NOT_FOUND


def test_pending_list_is_newest_first_and_paginated(client, connection, people, record_property):
    record_property("wi", "add-author-questions#1.3")
    newest = _asked(client, people["veli"], body="yeni")
    oldest = _asked(client, people["ayse"], body="eski")
    _set_time(connection, newest, "created_at", 2)
    _set_time(connection, oldest, "created_at", 1)

    assert _bodies(_pending(client, people["ali"])) == ["yeni", "eski"]
    page = _pending(client, people["ali"], limit=1, offset=1)
    assert _bodies(page) == ["eski"]
    assert page["questionsCount"] == 2


def test_answered_list_is_last_answered_first_and_paginated(client, connection, people, record_property):
    record_property("wi", "add-author-questions#1.3")
    first = _asked(client, people["veli"], body="önce sorulan")
    second = _asked(client, people["ayse"], body="sonra sorulan")
    _set_time(connection, first, "created_at", 1)
    _set_time(connection, second, "created_at", 2)
    for question_id in (second, first):
        assert _answer(client, people["ali"], question_id).status_code == 200
    _set_time(connection, second, "answered_at", 3)
    _set_time(connection, first, "answered_at", 4)

    assert _bodies(_answered(client)) == ["önce sorulan", "sonra sorulan"]
    page = _answered(client, limit=1)
    assert _bodies(page) == ["önce sorulan"]
    assert page["questionsCount"] == 2
    assert _bodies(_answered(client, limit=1, offset=1)) == ["sonra sorulan"]


def test_lists_return_twenty_questions_by_default(client, people, record_property):
    record_property("wi", "add-author-questions#1.3")
    for number in range(21):
        _asked(client, _register(client, f"okur{number}"))

    pending = _pending(client, people["ali"])

    assert len(pending["questions"]) == 20
    assert pending["questionsCount"] == 21
    for item in _pending(client, people["ali"], limit=21)["questions"]:
        assert _answer(client, people["ali"], item["id"]).status_code == 200
    answered = _answered(client)
    assert len(answered["questions"]) == 20
    assert answered["questionsCount"] == 21


@pytest.mark.parametrize(
    ("query", "errors"),
    [
        ({"limit": "-1"}, {"limit": [INVALID]}),
        ({"offset": "abc"}, {"offset": [INVALID]}),
        ({"limit": "-1", "offset": "abc"}, {"limit": [INVALID], "offset": [INVALID]}),
    ],
)
def test_invalid_pagination_is_rejected_by_both_lists(client, people, record_property, query, errors):
    record_property("wi", "add-author-questions#1.3")

    responses = [
        client.get("/api/questions/pending", headers=people["ali"], params=query),
        client.get("/api/questions", params={"author": "ali", **query}),
    ]

    for response in responses:
        assert response.status_code == 422
        assert response.json() == {"errors": errors}
