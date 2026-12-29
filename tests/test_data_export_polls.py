"""Dışa aktarmadaki anketler ve oylar: `articles[].poll` ve `pollVotes`."""


def _register(client, username):
    user = {"username": username, "email": f"{username}@jake.jake", "password": "jakejake"}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _article(client, headers, title, **fields):
    article = {"title": title, "description": "d", "body": "b", **fields}
    response = client.post("/api/articles", headers=headers, json={"article": article})
    assert response.status_code == 201
    return {"slug": response.json()["article"]["slug"], "title": title}


def _poll(client, headers, article, question, options):
    body = {"poll": {"question": question, "options": options}}
    response = client.put(f"/api/articles/{article['slug']}/poll", headers=headers, json=body)
    assert response.status_code == 200
    return [option["id"] for option in response.json()["poll"]["options"]]


def _vote(client, headers, article, option_id):
    path = f"/api/articles/{article['slug']}/poll/vote"
    assert client.post(path, headers=headers, json={"vote": {"optionId": option_id}}).status_code == 200


def _export(client, headers):
    response = client.get("/api/user/export", headers=headers)
    assert response.status_code == 200
    return response.json()


def test_export_articles_have_their_poll_or_null(client, record_property):
    record_property("wi", "add-article-polls#1.5")
    ali = _register(client, "ali")
    published = _article(client, ali, "anketli")
    draft = _article(client, ali, "taslak", draft=True)
    _article(client, ali, "anketsiz")
    _poll(client, ali, published, "Hangisi?", ["Rust", "Go", "Zig"])
    _poll(client, ali, draft, "Ne zaman?", ["Şimdi", "Sonra"])

    exported = {item["title"]: item["poll"] for item in _export(client, ali)["articles"]}

    assert exported == {
        "anketli": {"question": "Hangisi?", "options": ["Rust", "Go", "Zig"]},
        "taslak": {"question": "Ne zaman?", "options": ["Şimdi", "Sonra"]},
        "anketsiz": None,
    }


def test_export_has_only_own_votes(client, record_property):
    record_property("wi", "add-article-polls#1.5")
    ali, veli, ayse = (_register(client, name) for name in ("ali", "veli", "ayse"))
    own = _article(client, ali, "alinin yazısı")
    theirs = _article(client, veli, "velinin yazısı")
    other = _article(client, veli, "oy verilmeyen")
    own_ids = _poll(client, ali, own, "Kendi?", ["Go", "Rust"])
    their_ids = _poll(client, veli, theirs, "Onun?", ["Evet", "Hayır"])
    other_ids = _poll(client, veli, other, "Başkasının?", ["Bir", "İki"])
    _vote(client, ali, own, own_ids[1])
    _vote(client, ali, theirs, their_ids[0])
    _vote(client, ayse, theirs, their_ids[1])
    _vote(client, ayse, other, other_ids[0])

    exported = _export(client, ali)["pollVotes"]

    assert sorted(exported, key=lambda item: item["question"]) == [
        {"question": "Kendi?", "option": "Rust", "article": own},
        {"question": "Onun?", "option": "Evet", "article": theirs},
    ]


def test_export_leaves_out_votes_on_deleted_articles_until_restored(client, record_property):
    record_property("wi", "add-article-polls#1.5")
    ali, veli = _register(client, "ali"), _register(client, "veli")
    theirs = _article(client, veli, "velinin yazısı")
    ids = _poll(client, veli, theirs, "Onun?", ["Evet", "Hayır"])
    _vote(client, ali, theirs, ids[0])
    assert client.delete(f"/api/articles/{theirs['slug']}", headers=veli).status_code == 204

    assert _export(client, ali)["pollVotes"] == []

    restore = f"/api/user/deleted-articles/{theirs['slug']}/restore"
    assert client.post(restore, headers=veli).status_code == 200
    assert _export(client, ali)["pollVotes"] == [{"question": "Onun?", "option": "Evet", "article": theirs}]
