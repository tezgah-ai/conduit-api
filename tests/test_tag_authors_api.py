"""`GET /api/tags/{tag}/authors`: etikette en çok yayımlanmış makalesi olan en fazla beş yazar."""
from datetime import datetime, timezone
from urllib.parse import quote

import pytest
from sqlalchemy import delete, update

from conduit.models.article import Article

FUTURE = "2099-01-15T12:30:00Z"


@pytest.fixture(autouse=True)
def no_articles(session):
    """Veritabanında önceden kalan makaleleri testin transaction'ı içinde kaldırır."""
    session.execute(delete(Article))
    session.commit()


def _register(client, username):
    """Kullanıcıyı kaydeder ve `Authorization` header'ını döner."""
    user = {"username": username, "email": f"{username}@jake.jake", "password": "jakejake"}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _create(client, headers, tags=("t",), **changes):
    article = {"title": "Başlık", "description": "Açıklama", "body": "Gövde", "tagList": list(tags), **changes}
    response = client.post("/api/articles", headers=headers, json={"article": article})
    assert response.status_code == 201
    return response.json()["article"]


def _block(client, headers, username):
    assert client.post(f"/api/profiles/{username}/block", headers=headers).status_code == 200


def _get(client, tag="t", headers=None):
    return client.get(f"/api/tags/{quote(tag, safe='')}/authors", headers=headers or {})


def _authors(client, tag="t", headers=None):
    """Listedeki (username, articlesCount) çiftleri."""
    response = _get(client, tag, headers)
    assert response.status_code == 200, response.text
    return [(author["username"], author["articlesCount"]) for author in response.json()["authors"]]


# 1.1: sayma, sıralama, sınır, sayılmayan makaleler, engel


def test_authors_are_ordered_by_article_count_with_image(client, record_property):
    record_property("wi", "add-tag-top-authors#1.1")
    ali, veli, ayse = (_register(client, name) for name in ("ali", "veli", "ayse"))
    image = "https://example.com/ali.png"
    assert client.put("/api/user", headers=ali, json={"user": {"image": image}}).status_code == 200
    for headers, count in ((veli, 1), (ali, 3), (ayse, 2)):
        for _ in range(count):
            _create(client, headers)

    response = _get(client)

    assert response.status_code == 200, response.text
    assert response.json() == {
        "authors": [
            {"username": "ali", "image": image, "articlesCount": 3},
            {"username": "ayse", "image": None, "articlesCount": 2},
            {"username": "veli", "image": None, "articlesCount": 1},
        ]
    }


def test_authors_are_limited_to_five_with_alphabetical_ties(client, record_property):
    record_property("wi", "add-tag-top-authors#1.1")
    # Kayıt ve yayım sırası alfabetik sıranın tersidir.
    users = {name: _register(client, name) for name in ("fatma", "elif", "deniz", "can", "burak", "asli")}
    for headers in users.values():
        _create(client, headers)
    _create(client, users["fatma"])

    assert _authors(client) == [("fatma", 2), ("asli", 1), ("burak", 1), ("can", 1), ("deniz", 1)]


def test_authors_count_only_published_undeleted_articles_with_the_exact_tag(client, record_property):
    record_property("wi", "add-tag-top-authors#1.1")
    ali, veli = _register(client, "ali"), _register(client, "veli")
    _create(client, ali)
    _create(client, ali, draft=True)
    _create(client, ali, publishAt=FUTURE)
    slug = _create(client, ali)["slug"]
    assert client.delete(f"/api/articles/{slug}", headers=ali).status_code == 204
    _create(client, ali, tags=["other"])
    _create(client, ali, tags=["T"])
    _create(client, veli, draft=True)

    assert _authors(client) == [("ali", 1)]
    # Kendi token'ı ile isteyen yazar için de taslaklar sayılmaz.
    assert _authors(client, headers=veli) == [("ali", 1)]


def test_authors_include_a_due_scheduled_article(client, session, record_property):
    record_property("wi", "add-tag-top-authors#1.1")
    slug = _create(client, _register(client, "ali"), publishAt=FUTURE)["slug"]
    # Yayın zamanı geçmişe alınır; makaleyi ilk okuyan istek yazar listesi olur.
    due = datetime(2002, 1, 1, tzinfo=timezone.utc)
    session.execute(update(Article).where(Article.slug == slug).values(publish_at=due))
    session.commit()

    assert _authors(client) == [("ali", 1)]


def test_blocked_author_is_removed_before_the_limit(client, record_property):
    record_property("wi", "add-tag-top-authors#1.1")
    ali = _register(client, "ali")
    names = ("yazar1", "yazar2", "yazar3", "yazar4", "yazar5", "yazar6")
    users = {name: _register(client, name) for name in names}
    for headers in users.values():
        _create(client, headers)
    _create(client, users["yazar1"])
    _block(client, ali, "yazar1")

    assert _authors(client, headers=ali) == [(name, 1) for name in names[1:]]
    assert _authors(client) == [("yazar1", 2), *((name, 1) for name in names[1:5])]


# 1.2: endpoint, isteğe bağlı oturum, etiket yolu


@pytest.mark.parametrize(
    "authorization", [None, "Token gecersiz", "Bearer x"], ids=["anonymous", "bad-token", "bad-scheme"]
)
def test_block_is_ignored_without_a_valid_token(client, record_property, authorization):
    record_property("wi", "add-tag-top-authors#1.2")
    ali, veli = _register(client, "ali"), _register(client, "veli")
    _create(client, ali)
    _create(client, veli)
    _block(client, ali, "veli")
    headers = {"Authorization": authorization} if authorization else None

    assert _authors(client, headers=headers) == [("ali", 1), ("veli", 1)]


def test_block_does_not_change_the_list_of_the_blocked_user(client, record_property):
    record_property("wi", "add-tag-top-authors#1.2")
    ali, veli = _register(client, "ali"), _register(client, "veli")
    _create(client, ali)
    _create(client, veli)
    _block(client, ali, "veli")

    assert _authors(client, headers=veli) == [("ali", 1), ("veli", 1)]


@pytest.mark.parametrize("tag", ["TAG-x", "no-tag-x", "\x00", "tag-x\x00"], ids=["case", "unknown", "nul", "with-nul"])
def test_unmatched_tag_returns_an_empty_list(client, record_property, tag):
    record_property("wi", "add-tag-top-authors#1.2")
    _create(client, _register(client, "ali"), tags=["tag-x"])

    response = _get(client, tag)

    assert response.status_code == 200, response.text
    assert response.json() == {"authors": []}


# 1.3: `/` içeren etiket


@pytest.mark.parametrize("tag", ["a/x", "a/x/authors"], ids=["slash", "ends-with-authors"])
def test_tag_with_a_slash_lists_its_authors(client, record_property, tag):
    record_property("wi", "add-tag-top-authors#1.3")
    _create(client, _register(client, "ali"), tags=[tag])
    _create(client, _register(client, "veli"), tags=["a"])

    assert _authors(client, tag) == [("ali", 1)]
