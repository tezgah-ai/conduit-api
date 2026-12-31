"""`question` ve `answer` bildirimleri."""
import pytest

PASSWORD = "jakejake"


def _register(client, username):
    user = {"username": username, "email": f"{username}@jake.jake", "password": PASSWORD}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


@pytest.fixture
def people(client):
    return {name: _register(client, name) for name in ("ali", "veli", "ayse")}


def _ask(client, headers, body="soru"):
    return client.post("/api/questions", headers=headers, json={"question": {"author": "ali", "body": body}})


def _asked(client, headers):
    response = _ask(client, headers)
    assert response.status_code == 201
    return response.json()["question"]["id"]


def _answer(client, headers, question_id, answer="cevap"):
    return client.put(f"/api/questions/{question_id}", headers=headers, json={"question": {"answer": answer}})


def _notifications(client, headers):
    response = client.get("/api/notifications", headers=headers)
    assert response.status_code == 200
    return response.json()


def _summary(page):
    return [(item["type"], item["actor"]["username"], item["article"]) for item in page["notifications"]]


def test_author_is_notified_of_a_question(client, people, record_property):
    record_property("wi", "add-author-questions#1.4")

    _asked(client, people["veli"])

    page = _notifications(client, people["ali"])
    assert _summary(page) == [("question", "veli", None)]
    assert page["unreadCount"] == 1
    for name in ("veli", "ayse"):
        assert _notifications(client, people[name])["notificationsCount"] == 0


def test_asker_is_notified_of_the_answer_once(client, people, record_property):
    record_property("wi", "add-author-questions#1.4")
    question_id = _asked(client, people["veli"])

    assert _answer(client, people["ali"], question_id).status_code == 200
    assert _answer(client, people["ali"], question_id, "ikinci").status_code == 422

    page = _notifications(client, people["veli"])
    assert _summary(page) == [("answer", "ali", None)]
    assert page["unreadCount"] == 1
    assert _notifications(client, people["ayse"])["notificationsCount"] == 0
    assert _summary(_notifications(client, people["ali"])) == [("question", "veli", None)]


def test_rejected_requests_create_no_notification(client, people, record_property):
    record_property("wi", "add-author-questions#1.4")
    question_id = _asked(client, people["veli"])

    assert _ask(client, people["veli"]).status_code == 422
    assert _ask(client, people["ayse"], body="").status_code == 422
    assert _answer(client, people["ali"], question_id, "").status_code == 422

    assert _notifications(client, people["ali"])["notificationsCount"] == 1
    assert _notifications(client, people["veli"])["notificationsCount"] == 0


@pytest.mark.parametrize("answered", [False, True], ids=["pending", "answered"])
def test_deleting_a_question_removes_only_its_notifications(client, people, record_property, answered):
    record_property("wi", "add-author-questions#1.4")
    removed = _asked(client, people["veli"])
    kept = _asked(client, people["ayse"])
    assert _answer(client, people["ali"], kept).status_code == 200
    if answered:
        assert _answer(client, people["ali"], removed).status_code == 200

    assert client.delete(f"/api/questions/{removed}", headers=people["ali"]).status_code == 204

    assert _summary(_notifications(client, people["ali"])) == [("question", "ayse", None)]
    assert _notifications(client, people["veli"])["notificationsCount"] == 0
    assert _summary(_notifications(client, people["ayse"])) == [("answer", "ali", None)]
