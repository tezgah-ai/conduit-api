"""Dışa aktarmadaki `articleNotes` alanı."""


def _register(client, username):
    """Kullanıcıyı kaydeder ve `Authorization` header'ını döner."""
    user = {"username": username, "email": f"{username}@jake.jake", "password": "jakejake"}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _article(client, headers, title):
    article = {"title": title, "description": "d", "body": "b"}
    response = client.post("/api/articles", headers=headers, json={"article": article})
    assert response.status_code == 201
    return {"slug": response.json()["article"]["slug"], "title": title}


def _note(client, headers, article, body):
    response = client.put(f"/api/articles/{article['slug']}/note", headers=headers, json={"note": {"body": body}})
    assert response.status_code == 200


def _export(client, headers):
    response = client.get("/api/user/export", headers=headers)
    assert response.status_code == 200
    return response


def test_export_without_notes_has_empty_list(client, record_property):
    record_property("wi", "add-article-notes#1.4")

    assert _export(client, _register(client, "ali")).json()["articleNotes"] == []


def test_export_has_only_own_notes_sorted_by_slug(client, record_property):
    record_property("wi", "add-article-notes#1.4")
    ali, ayse = _register(client, "ali"), _register(client, "ayse")
    # Oluşturma ve not yazma sırası `slug` sırasından farklıdır.
    last = _article(client, ayse, "zeytin")
    first = _article(client, ali, "armut")
    middle = _article(client, ayse, "muz")
    for article in (last, first, middle):
        _note(client, ali, article, f"{article['title']} notu")
    _note(client, ayse, first, "aysenin gizli notu")

    response = _export(client, ali)

    assert response.json()["articleNotes"] == [
        {**article, "body": f"{article['title']} notu"} for article in (first, middle, last)
    ]
    assert "aysenin gizli notu" not in response.text


def test_export_notes_are_not_paginated(client, record_property):
    record_property("wi", "add-article-notes#1.4")
    writer, reader = _register(client, "writer"), _register(client, "reader")
    articles = [_article(client, writer, f"makale {number:02}") for number in range(21)]
    for article in articles:
        _note(client, reader, article, "not")

    exported = _export(client, reader).json()["articleNotes"]

    assert exported == sorted(({**article, "body": "not"} for article in articles), key=lambda item: item["slug"])


def test_export_has_no_note_of_a_deleted_article(client, record_property):
    record_property("wi", "add-article-notes#1.5")
    writer, reader = _register(client, "writer"), _register(client, "reader")
    deleted = _article(client, writer, "silinecek")
    kept = _article(client, writer, "kalan")
    _note(client, reader, deleted, "silinen makalenin notu")
    _note(client, reader, kept, "kalan not")
    assert client.delete(f"/api/articles/{deleted['slug']}", headers=writer).status_code == 204

    response = _export(client, reader)

    assert response.json()["articleNotes"] == [{**kept, "body": "kalan not"}]
    assert "silinen makalenin notu" not in response.text
