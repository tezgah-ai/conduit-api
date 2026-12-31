"""Dışa aktarma: `mutedAuthors` alanı."""


def _register(client, username):
    user = {"username": username, "email": f"{username}@jake.jake", "password": "jakejake"}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _mute(client, headers, username):
    assert client.post(f"/api/profiles/{username}/mute", headers=headers).status_code == 200


def _export(client, headers):
    response = client.get("/api/user/export", headers=headers)
    assert response.status_code == 200
    return response.json()


def test_export_has_own_muted_authors_sorted(client, record_property):
    record_property("wi", "add-author-muting#1.5")
    ali, veli = _register(client, "ali"), _register(client, "veli")
    for name in ("zeki", "ayse", "mert"):
        _register(client, name)
        _mute(client, ali, name)
    _mute(client, veli, "ali")
    assert client.delete("/api/profiles/mert/mute", headers=ali).status_code == 200

    assert _export(client, ali)["mutedAuthors"] == ["ayse", "zeki"]
    assert _export(client, veli)["mutedAuthors"] == ["ali"]


def test_export_without_muted_authors_has_empty_list(client, record_property):
    record_property("wi", "add-author-muting#1.5")
    ali, veli = _register(client, "ali"), _register(client, "veli")
    _mute(client, veli, "ali")

    assert _export(client, ali)["mutedAuthors"] == []
