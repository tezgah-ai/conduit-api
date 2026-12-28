"""Dışa aktarma: `followedTags` alanı."""


def _register(client, username):
    user = {"username": username, "email": f"{username}@jake.jake", "password": "jakejake"}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _follow_tag(client, headers, tag):
    assert client.post(f"/api/tags/{tag}/follow", headers=headers).status_code == 200


def _export(client, headers):
    response = client.get("/api/user/export", headers=headers)
    assert response.status_code == 200
    return response.json()


def test_export_has_own_followed_tags_sorted(client, record_property):
    record_property("wi", "add-tag-following#1.5")
    ali, veli = _register(client, "ali"), _register(client, "veli")
    for tag in ("rust", "go", "python"):
        _follow_tag(client, ali, tag)
    _follow_tag(client, veli, "java")
    assert client.delete("/api/tags/python/follow", headers=ali).status_code == 200

    assert _export(client, ali)["followedTags"] == ["go", "rust"]


def test_export_without_followed_tags_has_empty_list(client, record_property):
    record_property("wi", "add-tag-following#1.5")

    assert _export(client, _register(client, "ali"))["followedTags"] == []
