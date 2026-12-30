"""Dışa aktarmadaki `reactions` alanı."""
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


def _react(client, headers, slug, kind):
    response = client.put(f"/api/articles/{slug}/reactions", headers=headers, json={"reaction": {"type": kind}})
    assert response.status_code == 200


def _exported(client, headers):
    response = client.get("/api/user/export", headers=headers)
    assert response.status_code == 200
    return sorted(response.json()["reactions"], key=lambda item: item["article"]["slug"])


def _item(kind, article):
    return {"type": kind, "article": {"slug": article["slug"], "title": article["title"]}}


def test_export_has_all_and_only_own_reactions(client, record_property):
    record_property("wi", "add-article-reactions#1.4")
    ali, veli, ayse = (_register(client, name) for name in ("ali", "veli", "ayse"))
    first = _article(client, veli, "birinci")
    second = _article(client, veli, "ikinci")

    assert _exported(client, ali) == []

    _react(client, ali, first["slug"], "funny")
    _react(client, ali, first["slug"], "moved")
    _react(client, ali, second["slug"], "thought")
    _react(client, ayse, first["slug"], "surprised")

    assert _exported(client, ali) == [_item("moved", first), _item("thought", second)]
    assert _exported(client, veli) == []

    assert client.delete(f"/api/articles/{second['slug']}/reactions", headers=ali).status_code == 200
    assert _exported(client, ali) == [_item("moved", first)]


def test_export_omits_reactions_on_deleted_articles_until_restored(client, record_property):
    record_property("wi", "add-article-reactions#1.4")
    ali, veli = (_register(client, name) for name in ("ali", "veli"))
    kept = _article(client, veli, "kalan")
    trashed = _article(client, veli, "silinen")
    _react(client, ali, kept["slug"], "funny")
    _react(client, ali, trashed["slug"], "moved")
    assert client.delete(f"/api/articles/{trashed['slug']}", headers=veli).status_code == 204

    assert _exported(client, ali) == [_item("funny", kept)]

    response = client.post(f"/api/user/deleted-articles/{trashed['slug']}/restore", headers=veli)
    assert response.status_code == 200
    assert _exported(client, ali) == [_item("funny", kept), _item("moved", trashed)]
