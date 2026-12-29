"""Dışa aktarma: `mutedTags` alanı."""


def _register(client, username):
    user = {"username": username, "email": f"{username}@jake.jake", "password": "jakejake"}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _mute_tag(client, headers, tag):
    assert client.post(f"/api/tags/{tag}/mute", headers=headers).status_code == 200


def _export(client, headers):
    response = client.get("/api/user/export", headers=headers)
    assert response.status_code == 200
    return response.json()


def test_export_has_own_muted_tags_sorted(client, record_property):
    record_property("wi", "add-tag-muting#1.6")
    ali, veli = _register(client, "ali"), _register(client, "veli")
    for tag in ("rust", "go", "python"):
        _mute_tag(client, ali, tag)
    _mute_tag(client, veli, "java")
    assert client.delete("/api/tags/python/mute", headers=ali).status_code == 200

    body = _export(client, ali)

    assert body["mutedTags"] == ["go", "rust"]
    assert body["followedTags"] == []


def test_export_without_muted_tags_has_empty_list(client, record_property):
    record_property("wi", "add-tag-muting#1.6")

    assert _export(client, _register(client, "ali"))["mutedTags"] == []
