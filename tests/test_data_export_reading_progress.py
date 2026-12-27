"""Dışa aktarmadaki okuma ilerlemesi: `readingProgress`."""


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


def _progress(client, headers, article, value):
    response = client.put(f"/api/articles/{article['slug']}/progress", headers=headers, json={"progress": value})
    assert response.status_code == 204


def _export(client, headers):
    response = client.get("/api/user/export", headers=headers)
    assert response.status_code == 200
    return response.json()


def test_export_has_only_own_progress_above_zero(client, record_property):
    record_property("wi", "add-reading-progress#1.5")
    writer = _register(client, "writer")
    reader = _register(client, "reader")
    other = _register(client, "other")
    read, finished, opened, theirs = (_article(client, writer, f"makale {name}") for name in "ABCD")
    _progress(client, reader, read, 40)
    _progress(client, reader, finished, 100)
    _progress(client, reader, opened, 0)
    _progress(client, other, read, 70)
    _progress(client, other, theirs, 20)

    exported = _export(client, reader)["readingProgress"]

    assert sorted(exported, key=lambda item: item["slug"]) == [
        {**read, "progress": 40},
        {**finished, "progress": 100},
    ]


def test_export_reading_progress_is_not_paginated(client, record_property):
    record_property("wi", "add-reading-progress#1.5")
    writer = _register(client, "writer")
    reader = _register(client, "reader")
    articles = [_article(client, writer, f"makale {number}") for number in range(21)]
    for article in articles:
        _progress(client, reader, article, 50)

    exported = _export(client, reader)["readingProgress"]

    assert sorted(exported, key=lambda item: item["slug"]) == sorted(
        ({**article, "progress": 50} for article in articles), key=lambda item: item["slug"]
    )
