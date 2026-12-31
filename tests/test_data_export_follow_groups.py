"""Dışa aktarmadaki yazar grupları: `followGroups`.

Sıra testi gerçekten commit edilen veriyle çalışır: her request kendi transaction'ında olur ve
kayıt zamanları, zaman nasıl üretilirse üretilsin, birbirinden farklıdır.
"""
import secrets

from fastapi.testclient import TestClient

from conduit.main import app

PASSWORD = "jakejake"


def _register(client, username):
    """Kullanıcıyı kaydeder ve `Authorization` header'ını döner."""
    user = {"username": username, "email": f"{username}@jake.jake", "password": PASSWORD}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _group(client, headers, name, *authors):
    response = client.post("/api/user/groups", headers=headers, json={"group": {"name": name}})
    assert response.status_code == 201
    group_id = response.json()["group"]["id"]
    for author in authors:
        assert client.post(f"/api/user/groups/{group_id}/authors/{author}", headers=headers).status_code == 200


def _export(client, headers):
    response = client.get("/api/user/export", headers=headers)
    assert response.status_code == 200
    return response.json()


def test_export_has_own_groups_oldest_first_with_alphabetical_authors(record_property):
    record_property("wi", "add-follow-groups#1.5")
    suffix = secrets.token_hex(6)
    client = TestClient(app)
    first, second, reader, other = (f"{name}-{suffix}" for name in ("ayse", "zeynep", "exp-r", "exp-o"))
    accounts = []
    try:
        for username in (first, second, reader, other):
            accounts.append(_register(client, username))
        author_headers, _, reader_headers, other_headers = accounts
        for headers in (reader_headers, other_headers):
            for author in (second, first):
                assert client.post(f"/api/profiles/{author}/follow", headers=headers).status_code == 200
        _group(client, reader_headers, "Yemek", second, first)
        _group(client, other_headers, "Başkasının", first)
        _group(client, reader_headers, "Yazılım")

        exported = _export(client, reader_headers)["followGroups"]
        of_author = _export(client, author_headers)["followGroups"]

        assert exported == [{"name": "Yemek", "authors": [first, second]}, {"name": "Yazılım", "authors": []}]
        assert of_author == []
    finally:
        for headers in accounts:
            client.request("DELETE", "/api/user", headers=headers, json={"user": {"password": PASSWORD}})
