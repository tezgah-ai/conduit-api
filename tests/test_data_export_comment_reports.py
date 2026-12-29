"""Dışa aktarmadaki `commentReports` alanı."""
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


def _report(client, headers, slug, comment_id, reason="insult"):
    url = f"/api/articles/{slug}/comments/{comment_id}/reports"
    response = client.post(url, headers=headers, json={"report": {"reason": reason}})
    assert response.status_code == 201


def _export(client, headers):
    response = client.get("/api/user/export", headers=headers)
    assert response.status_code == 200
    return response


def _reported(client, headers):
    return sorted(_export(client, headers).json()["commentReports"], key=lambda item: item["commentId"])


def _item(comment_id, article, reason="insult"):
    reference = {"slug": article["slug"], "title": article["title"]}
    return {"commentId": comment_id, "reason": reason, "article": reference}


def test_export_has_only_own_reports_without_comment_text(client, record_property):
    record_property("wi", "add-comment-reports#1.5")
    ali, veli, ayse = (_register(client, name) for name in ("ali", "veli", "ayse"))
    article = _article(client, veli, "velinin makalesi")
    reported = _comment(client, veli, article["slug"], "velinin yorum metni")
    other = _comment(client, veli, article["slug"], "öteki yorum metni")

    assert _reported(client, ali) == []

    _report(client, ali, article["slug"], reported)
    _report(client, ayse, article["slug"], reported, "spam")
    _report(client, ayse, article["slug"], other)
    response = _export(client, ali)

    assert response.json()["commentReports"] == [_item(reported, article)]
    assert "velinin yorum metni" not in response.text


def test_export_includes_closed_reports_and_reports_of_hidden_comments(client, record_property):
    record_property("wi", "add-comment-reports#1.5")
    ali, veli = (_register(client, name) for name in ("ali", "veli"))
    article = _article(client, veli, "velinin makalesi")
    closed = _comment(client, veli, article["slug"])
    hidden = _comment(client, veli, article["slug"])
    _report(client, ali, article["slug"], closed, "harassment")
    _report(client, ali, article["slug"], hidden, "other")
    url = f"/api/articles/{article['slug']}/comments"
    assert client.delete(f"{url}/{closed}/reports", headers=veli).status_code == 204
    assert client.post(f"{url}/{hidden}/hide", headers=veli).status_code == 200

    assert _reported(client, ali) == [_item(closed, article, "harassment"), _item(hidden, article, "other")]


def test_export_omits_reports_of_deleted_articles_until_restored(client, record_property):
    record_property("wi", "add-comment-reports#1.5")
    ali, veli = (_register(client, name) for name in ("ali", "veli"))
    kept = _article(client, veli, "kalan")
    trashed = _article(client, veli, "silinen")
    kept_comment = _comment(client, veli, kept["slug"])
    trashed_comment = _comment(client, veli, trashed["slug"])
    _report(client, ali, kept["slug"], kept_comment)
    _report(client, ali, trashed["slug"], trashed_comment)
    assert client.delete(f"/api/articles/{trashed['slug']}", headers=veli).status_code == 204

    assert _reported(client, ali) == [_item(kept_comment, kept)]

    response = client.post(f"/api/user/deleted-articles/{trashed['slug']}/restore", headers=veli)
    assert response.status_code == 200
    assert _reported(client, ali) == [_item(kept_comment, kept), _item(trashed_comment, trashed)]
