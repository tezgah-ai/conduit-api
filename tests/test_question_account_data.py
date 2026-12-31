"""Soruların hesapla silinmesi ve veri dışa aktarmasında yer alması."""
from datetime import datetime

import pytest
from sqlalchemy import func, select

PASSWORD = "jakejake"


def _register(client, username):
    user = {"username": username, "email": f"{username}@jake.jake", "password": PASSWORD}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


@pytest.fixture
def people(client):
    return {name: _register(client, name) for name in ("ali", "veli", "ayse")}


def _asked(client, headers, author, body):
    response = client.post("/api/questions", headers=headers, json={"question": {"author": author, "body": body}})
    assert response.status_code == 201
    return response.json()["question"]["id"]


def _answer(client, headers, question_id, answer):
    response = client.put(f"/api/questions/{question_id}", headers=headers, json={"question": {"answer": answer}})
    assert response.status_code == 200


def _export(client, headers):
    response = client.get("/api/user/export", headers=headers)
    assert response.status_code == 200
    return response.json()


@pytest.mark.parametrize("gone", ["veli", "ali"], ids=["asker", "author"])
def test_account_deletion_removes_asked_and_received_questions(client, connection, people, record_property, gone):
    record_property("wi", "add-author-questions#1.6")
    from conduit.models.notification import Notification
    from conduit.models.question import Question

    answered = _asked(client, people["veli"], "ali", "cevaplanan")
    _answer(client, people["ali"], answered, "cevap")
    _asked(client, people["veli"], "ayse", "velinin sorusu")
    _asked(client, people["ayse"], "ali", "aysenin sorusu")

    response = client.request("DELETE", "/api/user", headers=people[gone], json={"user": {"password": PASSWORD}})

    assert response.status_code == 204
    # `veli` silinince yalnızca `ayse`nin sorusu, `ali` silinince yalnızca `veli`nin `ayse`ye sorusu kalır.
    assert connection.execute(select(func.count()).select_from(Question)).scalar_one() == 1
    assert connection.execute(select(func.count()).select_from(Notification)).scalar_one() == 1


def test_export_has_asked_and_received_questions(client, people, record_property):
    record_property("wi", "add-author-questions#1.6")
    answered = _asked(client, people["veli"], "ali", "cevaplanan")
    _answer(client, people["ali"], answered, "cevap")
    _asked(client, people["veli"], "ayse", "bekleyen")

    veli = _export(client, people["veli"])
    ali = _export(client, people["ali"])

    asked = sorted(veli["askedQuestions"], key=lambda item: item["body"])
    assert [set(item) for item in asked] == [{"author", "body", "answer", "createdAt", "answeredAt"}] * 2
    assert [(item["author"], item["body"], item["answer"]) for item in asked] == [
        ("ayse", "bekleyen", None),
        ("ali", "cevaplanan", "cevap"),
    ]
    assert asked[0]["answeredAt"] is None
    assert datetime.fromisoformat(asked[1]["answeredAt"]).tzinfo is not None
    assert all(datetime.fromisoformat(item["createdAt"]).tzinfo is not None for item in asked)
    assert veli["receivedQuestions"] == []
    assert ali["askedQuestions"] == []
    assert ali["receivedQuestions"] == [
        {
            "asker": "veli",
            "body": "cevaplanan",
            "answer": "cevap",
            "createdAt": asked[1]["createdAt"],
            "answeredAt": asked[1]["answeredAt"],
        }
    ]


def test_export_of_user_without_questions_has_empty_lists(client, people, record_property):
    record_property("wi", "add-author-questions#1.6")
    _asked(client, people["veli"], "ali", "soru")

    body = _export(client, people["ayse"])

    assert body["askedQuestions"] == []
    assert body["receivedQuestions"] == []
