"""Dışa aktarmadaki `highlights` alanı."""


def _register(client, username):
    """Kullanıcıyı kaydeder ve `Authorization` header'ını döner."""
    user = {"username": username, "email": f"{username}@jake.jake", "password": "jakejake"}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _article(client, headers, title):
    article = {"title": title, "description": "d", "body": "gövde"}
    response = client.post("/api/articles", headers=headers, json={"article": article})
    assert response.status_code == 201
    return {"slug": response.json()["article"]["slug"], "title": title}


def _highlight(client, headers, article, text, occurrence=0):
    body = {"highlight": {"text": text, "occurrence": occurrence}}
    response = client.post(f"/api/articles/{article['slug']}/highlights", headers=headers, json=body)
    assert response.status_code == 201


def _export(client, headers):
    response = client.get("/api/user/export", headers=headers)
    assert response.status_code == 200
    return response


def test_export_without_highlights_has_empty_list(client, record_property):
    record_property("wi", "add-article-highlights#1.4")

    assert _export(client, _register(client, "ali")).json()["highlights"] == []


def test_export_has_only_own_highlights_sorted_by_slug_then_saving_order(client, record_property):
    record_property("wi", "add-article-highlights#1.4")
    ali, ayse = _register(client, "ali"), _register(client, "ayse")
    # Oluşturma ve saklama sırası `slug` sırasından farklıdır.
    last = _article(client, ayse, "zeytin")
    first = _article(client, ali, "armut")
    _highlight(client, ali, last, "c cümlesi")
    _highlight(client, ali, first, "b cümlesi", 3)
    _highlight(client, ali, last, "a cümlesi")
    _highlight(client, ali, first, "b cümlesi", 1)
    _highlight(client, ayse, first, "aysenin gizli cümlesi")

    response = _export(client, ali)

    assert response.json()["highlights"] == [
        {**first, "text": "b cümlesi"},
        {**first, "text": "b cümlesi"},
        {**last, "text": "c cümlesi"},
        {**last, "text": "a cümlesi"},
    ]
    assert "aysenin gizli cümlesi" not in response.text


def test_export_keeps_highlight_removed_from_body_with_current_slug_and_title(client, record_property):
    record_property("wi", "add-article-highlights#1.4")
    writer, reader = _register(client, "writer"), _register(client, "reader")
    article = _article(client, writer, "eski başlık")
    _highlight(client, reader, article, "gövde")
    changed = {"article": {"title": "yeni başlık", "body": "bambaşka"}}
    response = client.put(f"/api/articles/{article['slug']}", headers=writer, json=changed)
    assert response.status_code == 200
    slug = response.json()["article"]["slug"]

    exported = _export(client, reader).json()["highlights"]

    assert exported == [{"slug": slug, "title": "yeni başlık", "text": "gövde"}]


def test_export_highlights_are_not_paginated(client, record_property):
    record_property("wi", "add-article-highlights#1.4")
    writer, reader = _register(client, "writer"), _register(client, "reader")
    article = _article(client, writer, "makale")
    for number in range(21):
        _highlight(client, reader, article, f"cümle {number}")

    exported = _export(client, reader).json()["highlights"]

    assert exported == [{**article, "text": f"cümle {number}"} for number in range(21)]


def test_export_has_no_highlight_of_a_deleted_article(client, record_property):
    record_property("wi", "add-article-highlights#1.4")
    writer, reader = _register(client, "writer"), _register(client, "reader")
    deleted = _article(client, writer, "silinecek")
    kept = _article(client, writer, "kalan")
    _highlight(client, reader, deleted, "silinen makalenin cümlesi")
    _highlight(client, reader, kept, "kalan cümle")
    assert client.delete(f"/api/articles/{deleted['slug']}", headers=writer).status_code == 204

    response = _export(client, reader)

    assert response.json()["highlights"] == [{**kept, "text": "kalan cümle"}]
    assert "silinen makalenin cümlesi" not in response.text
