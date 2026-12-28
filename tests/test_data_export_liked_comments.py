"""Dışa aktarmadaki `likedComments` alanı."""
from sqlalchemy import event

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


def _comment(client, headers, slug, body="yorum"):
    response = client.post(f"/api/articles/{slug}/comments", headers=headers, json={"comment": {"body": body}})
    assert response.status_code == 201
    return response.json()["comment"]["id"]


def _like(client, headers, slug, comment_id, method="POST"):
    response = client.request(method, f"/api/articles/{slug}/comments/{comment_id}/like", headers=headers)
    assert response.status_code == 200


def _export(client, headers):
    response = client.get("/api/user/export", headers=headers)
    assert response.status_code == 200
    return response


def _liked(client, headers):
    return sorted(_export(client, headers).json()["likedComments"], key=lambda item: item["id"])


def _item(comment_id, article):
    return {"id": comment_id, "article": {"slug": article["slug"], "title": article["title"]}}


def test_export_has_only_own_liked_comments_without_their_text(client, record_property):
    record_property("wi", "add-comment-likes#1.5")
    ali, veli, ayse = (_register(client, name) for name in ("ali", "veli", "ayse"))
    article = _article(client, veli, "velinin makalesi")
    liked = _comment(client, veli, article["slug"], "velinin yorum metni")
    other = _comment(client, veli, article["slug"], "öteki yorum metni")

    assert _liked(client, ali) == []

    _like(client, ali, article["slug"], liked)
    _like(client, ayse, article["slug"], liked)
    _like(client, ayse, article["slug"], other)
    response = _export(client, ali)

    assert response.json()["likedComments"] == [_item(liked, article)]
    assert "velinin yorum metni" not in response.text


def test_export_includes_hidden_comments_and_drops_removed_likes(client, record_property):
    record_property("wi", "add-comment-likes#1.5")
    ali, veli = (_register(client, name) for name in ("ali", "veli"))
    article = _article(client, veli, "velinin makalesi")
    hidden = _comment(client, veli, article["slug"])
    removed = _comment(client, veli, article["slug"])
    _like(client, ali, article["slug"], hidden)
    _like(client, ali, article["slug"], removed)
    response = client.post(f"/api/articles/{article['slug']}/comments/{hidden}/hide", headers=veli)
    assert response.status_code == 200

    _like(client, ali, article["slug"], removed, "DELETE")

    assert _liked(client, ali) == [_item(hidden, article)]


def test_export_omits_liked_comments_of_deleted_articles_until_restored(client, record_property):
    record_property("wi", "add-comment-likes#1.5")
    ali, veli = (_register(client, name) for name in ("ali", "veli"))
    kept = _article(client, veli, "kalan")
    trashed = _article(client, veli, "silinen")
    kept_comment = _comment(client, veli, kept["slug"])
    trashed_comment = _comment(client, veli, trashed["slug"])
    _like(client, ali, kept["slug"], kept_comment)
    _like(client, ali, trashed["slug"], trashed_comment)
    assert client.delete(f"/api/articles/{trashed['slug']}", headers=veli).status_code == 204

    assert _liked(client, ali) == [_item(kept_comment, kept)]

    response = client.post(f"/api/user/deleted-articles/{trashed['slug']}/restore", headers=veli)
    assert response.status_code == 200
    assert _liked(client, ali) == [_item(kept_comment, kept), _item(trashed_comment, trashed)]


def test_export_query_count_does_not_grow_with_liked_comments(client, connection, record_property):
    record_property("wi", "add-comment-likes#1.5")
    ali, veli = (_register(client, name) for name in ("ali", "veli"))

    def add(number):
        article = _article(client, veli, f"makale {number}")
        _like(client, ali, article["slug"], _comment(client, veli, article["slug"]))

    def measure():
        statements = []

        def count(conn, cursor, statement, parameters, context, executemany):
            statements.append(statement)

        event.listen(connection, "before_cursor_execute", count)
        try:
            liked = _liked(client, ali)
        finally:
            event.remove(connection, "before_cursor_execute", count)
        return len(statements), len(liked)

    add(0)
    one_count, one = measure()
    for number in range(1, 5):
        add(number)

    many_count, many = measure()

    assert (one, many) == (1, 5)
    assert many_count <= one_count
