"""Dışa aktarmadaki `typoSuggestions` alanı."""
from datetime import datetime

from sqlalchemy import event

PASSWORD = "jakejake"


def _register(client, username):
    user = {"username": username, "email": f"{username}@jake.jake", "password": PASSWORD}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _article(client, headers, title):
    article = {"title": title, "description": "d", "body": "b"}
    response = client.post("/api/articles", headers=headers, json={"article": article})
    assert response.status_code == 201
    return response.json()["article"]


def _send(client, headers, slug, original, correction="doğrusu"):
    payload = {"suggestion": {"original": original, "correction": correction}}
    response = client.post(f"/api/articles/{slug}/suggestions", headers=headers, json=payload)
    assert response.status_code == 201, response.text
    return response.json()["suggestion"]


def _export(client, headers):
    response = client.get("/api/user/export", headers=headers)
    assert response.status_code == 200
    return response


def _suggested(client, headers):
    items = _export(client, headers).json()["typoSuggestions"]
    return sorted(
        ({**item, "createdAt": datetime.fromisoformat(item["createdAt"])} for item in items),
        key=lambda item: item["original"],
    )


def _item(suggestion, article, status="pending"):
    return {
        "original": suggestion["original"],
        "correction": suggestion["correction"],
        "status": status,
        "createdAt": datetime.fromisoformat(suggestion["createdAt"]),
        "article": {"slug": article["slug"], "title": article["title"]},
    }


def test_export_has_only_suggestions_sent_by_the_user(client, record_property):
    record_property("wi", "add-typo-suggestions#1.5")
    ali, veli, ayse = (_register(client, name) for name in ("ali", "veli", "ayse"))
    theirs = _article(client, veli, "velinin makalesi")
    own = _article(client, ali, "alinin makalesi")

    assert _suggested(client, ali) == []

    first = _send(client, ali, theirs["slug"], "a-hatalı")
    second = _send(client, ali, theirs["slug"], "b-hatalı")
    _send(client, ayse, theirs["slug"], "aysenin velideki metni")
    _send(client, ayse, own["slug"], "aysenin alideki metni")
    url = f"/api/articles/{theirs['slug']}/suggestions/{second['id']}"
    assert client.put(url, headers=veli, json={"suggestion": {"status": "declined"}}).status_code == 200

    assert _suggested(client, ali) == [_item(first, theirs), _item(second, theirs, "declined")]


def test_export_omits_suggestions_of_deleted_articles_until_restored(client, record_property):
    record_property("wi", "add-typo-suggestions#1.5")
    ali, veli = (_register(client, name) for name in ("ali", "veli"))
    kept = _article(client, veli, "kalan")
    trashed = _article(client, veli, "silinen")
    first = _send(client, ali, kept["slug"], "a-hatalı")
    second = _send(client, ali, trashed["slug"], "b-hatalı")
    assert client.delete(f"/api/articles/{trashed['slug']}", headers=veli).status_code == 204

    assert _suggested(client, ali) == [_item(first, kept)]

    response = client.post(f"/api/user/deleted-articles/{trashed['slug']}/restore", headers=veli)
    assert response.status_code == 200
    assert _suggested(client, ali) == [_item(first, kept), _item(second, trashed)]


def test_export_query_count_does_not_grow_with_suggestions(client, connection, record_property):
    record_property("wi", "add-typo-suggestions#1.5")
    ali = _register(client, "ali")

    def add(number):
        author = _register(client, f"writer{number}")
        article = _article(client, author, f"makale {number}")
        _send(client, ali, article["slug"], f"hata {number}")

    def measure():
        statements = []

        def count(conn, cursor, statement, parameters, context, executemany):
            statements.append(statement)

        event.listen(connection, "before_cursor_execute", count)
        try:
            body = _export(client, ali).json()
        finally:
            event.remove(connection, "before_cursor_execute", count)
        return len(statements), len(body["typoSuggestions"])

    add(0)
    few_count, few = measure()
    for number in range(1, 6):
        add(number)

    many_count, many = measure()

    assert (few, many) == (1, 6)
    assert many_count <= few_count
