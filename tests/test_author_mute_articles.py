"""Sessize alınan yazarların makale listelerine etkisi: `/api/articles/feed` ve `/api/articles?hideMuted=true`."""
import pytest


def _register(client, username):
    user = {"username": username, "email": f"{username}@jake.jake", "password": "jakejake"}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _article(client, headers, title, *tags):
    article = {"title": title, "description": "d", "body": "b", "tagList": list(tags)}
    response = client.post("/api/articles", headers=headers, json={"article": article})
    assert response.status_code == 201
    return response.json()["article"]


def _mute(client, headers, username):
    response = client.post(f"/api/profiles/{username}/mute", headers=headers)
    assert response.status_code == 200, response.text


def _follow(client, headers, username):
    assert client.post(f"/api/profiles/{username}/follow", headers=headers).status_code == 200


def _titles(client, path, headers=None):
    """Listedeki başlıklar ve `articlesCount`."""
    response = client.get(path, headers=headers or {})
    assert response.status_code == 200, response.text
    body = response.json()
    return [article["title"] for article in body["articles"]], body["articlesCount"]


def test_feed_excludes_muted_authors_from_followed_authors_and_tags(client, record_property):
    record_property("wi", "add-author-muting#1.4")
    ali, veli, ayse, zeki = (_register(client, name) for name in ("ali", "veli", "ayse", "zeki"))
    _follow(client, ali, "veli")
    _follow(client, ali, "ayse")
    assert client.post("/api/tags/t/follow", headers=ali).status_code == 200
    _article(client, veli, "A")
    _article(client, veli, "B", "t")
    _article(client, ayse, "C")
    _article(client, zeki, "D", "t")
    _mute(client, ali, "veli")
    _mute(client, ali, "zeki")

    assert _titles(client, "/api/articles/feed", ali) == (["C"], 1)


def test_feed_pages_are_filled_after_muted_articles_are_removed(client, record_property):
    record_property("wi", "add-author-muting#1.4")
    ali, veli, ayse = (_register(client, name) for name in ("ali", "veli", "ayse"))
    _follow(client, ali, "veli")
    _follow(client, ali, "ayse")
    for title, author in (("A", veli), ("B", ayse), ("C", veli), ("D", ayse), ("E", veli)):
        _article(client, author, title)
    _mute(client, ali, "ayse")

    assert _titles(client, "/api/articles/feed?limit=2", ali) == (["E", "C"], 3)
    assert _titles(client, "/api/articles/feed?limit=2&offset=2", ali) == (["A"], 3)


def test_feed_is_filtered_only_for_the_user_who_muted(client, record_property):
    record_property("wi", "add-author-muting#1.4")
    ali, veli, ayse = (_register(client, name) for name in ("ali", "veli", "ayse"))
    _follow(client, ali, "veli")
    _follow(client, ayse, "veli")
    _article(client, veli, "A")
    _mute(client, ali, "veli")

    assert _titles(client, "/api/articles/feed", ali) == ([], 0)
    assert _titles(client, "/api/articles/feed", ayse) == (["A"], 1)


@pytest.mark.parametrize("sort", ["", "&sort=favorites"], ids=["newest", "favorites"])
def test_hide_muted_excludes_muted_authors_and_tags(client, record_property, sort):
    record_property("wi", "add-author-muting#1.4")
    ali, veli, ayse = (_register(client, name) for name in ("ali", "veli", "ayse"))
    _article(client, veli, "A", "u")
    _article(client, ayse, "B", "u")
    _article(client, ayse, "C", "t", "u")
    _mute(client, ali, "veli")
    assert client.post("/api/tags/t/mute", headers=ali).status_code == 200

    assert _titles(client, f"/api/articles?hideMuted=true{sort}", ali) == (["B"], 1)
    assert _titles(client, f"/api/articles?tag=u&hideMuted=true{sort}", ali) == (["B"], 1)
    assert _titles(client, f"/api/articles?author=veli&hideMuted=true{sort}", ali) == ([], 0)


def test_hide_muted_pages_are_filled_after_muted_articles_are_removed(client, record_property):
    record_property("wi", "add-author-muting#1.4")
    ali, veli, ayse = (_register(client, name) for name in ("ali", "veli", "ayse"))
    for title, author in (("A", veli), ("B", ayse), ("C", veli), ("D", ayse), ("E", veli)):
        _article(client, author, title)
    _mute(client, ali, "ayse")

    assert _titles(client, "/api/articles?hideMuted=true&limit=2", ali) == (["E", "C"], 3)
    assert _titles(client, "/api/articles?hideMuted=true&limit=2&offset=2", ali) == (["A"], 3)


@pytest.mark.parametrize("query", ["", "?hideMuted=false", "?hideMuted=1", "?tag=t", "?author=veli"])
def test_list_without_hide_muted_true_is_not_filtered(client, record_property, query):
    record_property("wi", "add-author-muting#1.4")
    ali, veli = _register(client, "ali"), _register(client, "veli")
    slug = _article(client, veli, "A", "t")["slug"]
    _mute(client, ali, "veli")

    assert _titles(client, f"/api/articles{query}", ali) == (["A"], 1)
    assert client.get(f"/api/articles/{slug}", headers=ali).status_code == 200


def test_hide_muted_is_ignored_without_token_and_for_other_users(client, record_property):
    record_property("wi", "add-author-muting#1.4")
    ali, veli, ayse = (_register(client, name) for name in ("ali", "veli", "ayse"))
    _article(client, veli, "A")
    _mute(client, ali, "veli")

    assert _titles(client, "/api/articles?hideMuted=true", ali) == ([], 0)
    assert _titles(client, "/api/articles?hideMuted=true") == (["A"], 1)
    assert _titles(client, "/api/articles?hideMuted=true", ayse) == (["A"], 1)


def test_unmuted_author_returns_to_feed_and_list(client, record_property):
    record_property("wi", "add-author-muting#1.4")
    ali, veli = _register(client, "ali"), _register(client, "veli")
    _follow(client, ali, "veli")
    _article(client, veli, "A")
    _mute(client, ali, "veli")
    assert _titles(client, "/api/articles/feed", ali) == ([], 0)
    assert _titles(client, "/api/articles?hideMuted=true", ali) == ([], 0)

    assert client.delete("/api/profiles/veli/mute", headers=ali).status_code == 200

    assert _titles(client, "/api/articles/feed", ali) == (["A"], 1)
    assert _titles(client, "/api/articles?hideMuted=true", ali) == (["A"], 1)
