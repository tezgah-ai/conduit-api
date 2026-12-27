"""Cevap bildirimi: `reply` türü; etiket ve engel kurallarıyla ilişkisi."""
import pytest

PASSWORD = "jakejake"
TITLE = "How to train your dragon"


def _register(client, username):
    """Kullanıcıyı kaydeder ve `Authorization` header'ını döner."""
    user = {"username": username, "email": f"{username}@jake.jake", "password": PASSWORD}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _article(client, headers):
    article = {"title": TITLE, "description": "d", "body": "b"}
    response = client.post("/api/articles", headers=headers, json={"article": article})
    assert response.status_code == 201
    return response.json()["article"]["slug"]


def _comment(client, headers, slug, body="yorum"):
    response = client.post(f"/api/articles/{slug}/comments", headers=headers, json={"comment": {"body": body}})
    assert response.status_code == 201
    return response.json()["comment"]["id"]


def _reply(client, headers, slug, comment_id, body="cevap"):
    path = f"/api/articles/{slug}/comments/{comment_id}/replies"
    response = client.post(path, headers=headers, json={"comment": {"body": body}})
    assert response.status_code == 201, response.text
    return response.json()["comment"]["id"]


def _setup(client, *names):
    """`writer`ın makalesinde `ali`nin yorumu; `veli` ve `names`: `(headers, slug, yorum id'si)`."""
    headers = {name: _register(client, name) for name in ("writer", "ali", "veli", *names)}
    slug = _article(client, headers["writer"])
    return headers, slug, _comment(client, headers["ali"], slug)


def _notifications(client, headers):
    response = client.get("/api/notifications", headers=headers)
    assert response.status_code == 200
    return response.json()


def _types(client, headers):
    """Kullanıcının bildirim türleri, ada göre sıralı."""
    return sorted(item["type"] for item in _notifications(client, headers)["notifications"])


def _block(client, headers, username):
    assert client.post(f"/api/profiles/{username}/block", headers=headers).status_code == 200


def test_comment_owner_gets_reply_and_article_author_gets_comment(client, record_property):
    record_property("wi", "add-comment-replies#1.4")
    headers, slug, comment = _setup(client)

    _reply(client, headers["veli"], slug, comment)

    body = _notifications(client, headers["ali"])
    assert body["notificationsCount"] == 1
    assert body["unreadCount"] == 1
    (item,) = body["notifications"]
    assert item["type"] == "reply"
    assert item["actor"]["username"] == "veli"
    assert item["article"] == {"slug": slug, "title": TITLE}
    assert item["read"] is False
    # Biri `ali`nin yorumu, öteki `veli`nin cevabı için.
    assert _types(client, headers["writer"]) == ["comment", "comment"]
    assert _types(client, headers["veli"]) == []


def test_reply_by_article_author_notifies_comment_owner(client, record_property):
    record_property("wi", "add-comment-replies#1.4")
    headers, slug, comment = _setup(client)

    _reply(client, headers["writer"], slug, comment, "@ali")

    assert _types(client, headers["ali"]) == ["reply"]
    assert _types(client, headers["writer"]) == ["comment"]


@pytest.mark.parametrize("body", ["cevap", "@writer"], ids=["plain", "mentioned"])
def test_article_author_as_comment_owner_gets_only_comment(client, record_property, body):
    record_property("wi", "add-comment-replies#1.4")
    headers = {name: _register(client, name) for name in ("writer", "veli")}
    slug = _article(client, headers["writer"])
    comment = _comment(client, headers["writer"], slug)

    _reply(client, headers["veli"], slug, comment, body)

    assert _types(client, headers["writer"]) == ["comment"]


def test_reply_to_own_comment_creates_no_reply_notification(client, record_property):
    record_property("wi", "add-comment-replies#1.4")
    headers, slug, comment = _setup(client)

    _reply(client, headers["ali"], slug, comment, "@ali")

    assert _types(client, headers["ali"]) == []
    assert _types(client, headers["writer"]) == ["comment", "comment"]


def test_mentioned_comment_owner_gets_only_reply_and_others_get_mention(client, record_property):
    record_property("wi", "add-comment-replies#1.4")
    headers, slug, comment = _setup(client, "ayse")

    _reply(client, headers["veli"], slug, comment, "@ali @ALI haklısın, @ayse")

    assert _types(client, headers["ali"]) == ["reply"]
    assert _types(client, headers["ayse"]) == ["mention"]


def test_comment_owner_does_not_count_toward_mention_limit(client, record_property):
    record_property("wi", "add-comment-replies#1.4")
    names = [f"user{number:02}" for number in range(11)]
    headers, slug, comment = _setup(client, *names)
    mentions = " ".join(f"@{name}" for name in names)

    _reply(client, headers["veli"], slug, comment, f"@ali {mentions}")

    assert _types(client, headers["ali"]) == ["reply"]
    assert [_types(client, headers[name]) for name in names] == [["mention"]] * 10 + [[]]


@pytest.mark.parametrize("body", ["cevap", "@ali haklısın, @ayse"], ids=["plain", "mention"])
def test_comment_owner_who_blocked_replier_gets_nothing(client, record_property, body):
    record_property("wi", "add-comment-replies#1.4")
    headers, slug, comment = _setup(client, "ayse")
    _block(client, headers["ali"], "veli")

    _reply(client, headers["veli"], slug, comment, body)

    assert _types(client, headers["ali"]) == []
    assert _types(client, headers["writer"]) == ["comment", "comment"]
    assert _types(client, headers["ayse"]) == (["mention"] if "@ayse" in body else [])


def test_user_blocked_by_article_author_creates_no_reply_notification(client, record_property):
    record_property("wi", "add-comment-replies#1.6")
    headers, slug, comment = _setup(client)
    _block(client, headers["writer"], "veli")

    path = f"/api/articles/{slug}/comments/{comment}/replies"
    response = client.post(path, headers=headers["veli"], json={"comment": {"body": "@ali"}})

    assert response.status_code == 403
    assert response.json() == {"errors": {"comments": ["blocked"]}}
    assert _types(client, headers["ali"]) == []
    assert _types(client, headers["writer"]) == ["comment"]


def test_deleting_reply_deletes_its_notifications(client, record_property):
    record_property("wi", "add-comment-replies#1.4")
    headers, slug, comment = _setup(client)
    reply = _reply(client, headers["veli"], slug, comment)
    assert _types(client, headers["ali"]) == ["reply"]

    response = client.delete(f"/api/articles/{slug}/comments/{reply}", headers=headers["veli"])

    assert response.status_code == 204
    assert _types(client, headers["ali"]) == []
    assert _types(client, headers["writer"]) == ["comment"]
