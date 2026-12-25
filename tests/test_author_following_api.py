"""Makale ve yorum okumalarında `author.following` alanı."""
import pytest
from sqlalchemy import event

ANONYMOUS_OR_BAD_TOKEN = pytest.mark.parametrize(
    "headers", [{}, {"Authorization": "Token abc.def.ghi"}], ids=["anonymous", "bad-token"]
)


def _register(client, username="jake"):
    """Kullanıcıyı kaydeder ve `Authorization` header'ını döner."""
    user = {"username": username, "email": f"{username}@jake.jake", "password": "jakejake"}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _article(client, headers, tag="following-tag"):
    """Makale oluşturur ve slug'ını döner."""
    article = {"title": "Takip", "description": "d", "body": "b", "tagList": [tag]}
    response = client.post("/api/articles", headers=headers, json={"article": article})
    assert response.status_code == 201
    return response.json()["article"]["slug"]


def _follow(client, headers, username):
    assert client.post(f"/api/profiles/{username}/follow", headers=headers).status_code == 200


def _get(client, path, headers=None):
    response = client.get(path, headers=headers or {})
    assert response.status_code == 200
    return response.json()


def _listed(client, tag, headers=None):
    """Listedeki makalelerin yazar adı -> `following` eşlemesi."""
    articles = _get(client, f"/api/articles?tag={tag}", headers)["articles"]
    return {article["author"]["username"]: article["author"]["following"] for article in articles}


@ANONYMOUS_OR_BAD_TOKEN
def test_single_article_shows_following_of_token_owner(client, record_property, headers):
    record_property("wi", "add-profiles#1.4")
    slug = _article(client, _register(client, "anna"))
    jake = _register(client)
    other = _register(client, "other")
    _follow(client, jake, "anna")
    path = f"/api/articles/{slug}"

    assert _get(client, path, jake)["article"]["author"]["following"] is True
    assert _get(client, path, other)["article"]["author"]["following"] is False
    assert _get(client, path, headers)["article"]["author"]["following"] is False


@ANONYMOUS_OR_BAD_TOKEN
def test_article_list_shows_following_of_token_owner(client, record_property, headers):
    record_property("wi", "add-profiles#1.4")
    _article(client, _register(client, "anna"))
    _article(client, _register(client, "bob"))
    jake = _register(client)
    other = _register(client, "other")
    _follow(client, jake, "anna")

    assert _listed(client, "following-tag", jake) == {"anna": True, "bob": False}
    assert _listed(client, "following-tag", other) == {"anna": False, "bob": False}
    assert _listed(client, "following-tag", headers) == {"anna": False, "bob": False}


@ANONYMOUS_OR_BAD_TOKEN
def test_comment_list_shows_following_of_token_owner(client, record_property, headers):
    record_property("wi", "add-profiles#1.4")
    anna = _register(client, "anna")
    bob = _register(client, "bob")
    slug = _article(client, bob)
    path = f"/api/articles/{slug}/comments"
    for author in (anna, bob):
        assert client.post(path, headers=author, json={"comment": {"body": "yorum"}}).status_code == 201
    jake = _register(client)
    _follow(client, jake, "anna")

    def following(request_headers):
        comments = _get(client, path, request_headers)["comments"]
        return {comment["author"]["username"]: comment["author"]["following"] for comment in comments}

    assert following(jake) == {"anna": True, "bob": False}
    assert following(headers) == {"anna": False, "bob": False}


def test_article_list_query_count_does_not_grow_with_authors(client, connection, record_property):
    record_property("wi", "add-profiles#1.4")
    jake = _register(client)
    groups = {"few-authors": ["a1", "a2"], "many-authors": ["b1", "b2", "b3", "b4", "b5", "b6"]}
    for tag, usernames in groups.items():
        for username in usernames:
            _article(client, _register(client, username), tag)
            _follow(client, jake, username)

    def select_count(tag):
        statements = []

        def collect(conn, cursor, statement, parameters, context, executemany):
            if statement.lstrip().upper().startswith(("SELECT", "WITH")):
                statements.append(statement)

        event.listen(connection, "before_cursor_execute", collect)
        try:
            listed = _listed(client, tag, jake)
        finally:
            event.remove(connection, "before_cursor_execute", collect)
        assert listed == dict.fromkeys(groups[tag], True)
        return len(statements)

    assert select_count("many-authors") == select_count("few-authors")
