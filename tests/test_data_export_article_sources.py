"""Dışa aktarmadaki makale kaynakları: `articles[].sources`."""


def _register(client, username):
    user = {"username": username, "email": f"{username}@jake.jake", "password": "jakejake"}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _article(client, headers, title, **fields):
    article = {"title": title, "description": "d", "body": "b", **fields}
    response = client.post("/api/articles", headers=headers, json={"article": article})
    assert response.status_code == 201


def test_export_articles_have_their_sources_in_stored_order(client, record_property):
    record_property("wi", "add-article-sources#1.4")
    ali = _register(client, "ali")
    first = {"name": "Z", "url": "https://example.com/z"}
    second = {"name": "A", "url": "https://example.com/a"}
    _article(client, ali, "kaynaklı", sources=[first, second])
    _article(client, ali, "taslak", draft=True, sources=[second])
    _article(client, ali, "kaynaksız")

    response = client.get("/api/user/export", headers=ali)

    assert response.status_code == 200
    exported = {item["title"]: item["sources"] for item in response.json()["articles"]}
    assert exported == {"kaynaklı": [first, second], "taslak": [second], "kaynaksız": []}
