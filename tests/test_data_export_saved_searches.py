"""Dışa aktarma: `savedSearches` alanı."""


def _register(client, username):
    user = {"username": username, "email": f"{username}@jake.jake", "password": "jakejake"}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _create(client, headers, name, q, **fields):
    body = {"savedSearch": {"name": name, "q": q, **fields}}
    response = client.post("/api/user/saved-searches", headers=headers, json=body)
    assert response.status_code == 201
    return response.json()["savedSearch"]["id"]


def _export(client, headers):
    response = client.get("/api/user/export", headers=headers)
    assert response.status_code == 200
    return response.json()


def test_export_has_own_saved_searches_oldest_first(client, record_property):
    record_property("wi", "add-saved-searches#1.4")
    ali, veli = _register(client, "ali"), _register(client, "veli")
    _create(client, ali, "B", "golang", period="week", sort="favorites")
    _create(client, ali, "A", "rust")

    assert _export(client, ali)["savedSearches"] == [
        {"name": "B", "q": "golang", "period": "week", "sort": "favorites", "notify": False},
        {"name": "A", "q": "rust", "period": None, "sort": None, "notify": False},
    ]
    assert _export(client, veli)["savedSearches"] == []


def test_export_follows_renaming_and_deleting(client, record_property):
    record_property("wi", "add-saved-searches#1.4")
    ali = _register(client, "ali")
    first = _create(client, ali, "Go", "golang")
    second = _create(client, ali, "Rust", "rust")
    _create(client, ali, "Zig", "zig")
    body = {"savedSearch": {"name": "Gopher"}}
    assert client.put(f"/api/user/saved-searches/{first}", headers=ali, json=body).status_code == 200
    assert client.delete(f"/api/user/saved-searches/{second}", headers=ali).status_code == 204

    exported = _export(client, ali)["savedSearches"]

    assert [(item["name"], item["q"]) for item in exported] == [("Gopher", "golang"), ("Zig", "zig")]
