"""Article döndüren cevaplardaki `readingProgress` alanı."""
import pytest
from sqlalchemy import event


def _register(client, username="jake"):
    """Kullanıcıyı kaydeder ve `Authorization` header'ını döner."""
    user = {"username": username, "email": f"{username}@jake.jake", "password": "jakejake"}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _create(client, headers, title="makale", **fields):
    article = {"title": title, "description": "d", "body": "b", **fields}
    response = client.post("/api/articles", headers=headers, json={"article": article})
    assert response.status_code == 201
    return response.json()["article"]


def _progress(client, slug, headers, value):
    response = client.put(f"/api/articles/{slug}/progress", headers=headers, json={"progress": value})
    assert response.status_code == 204


def _article(client, method, path, headers, **kwargs):
    response = client.request(method, path, headers=headers, **kwargs)
    assert response.status_code == 200
    return response.json()["article"]


def _listed(client, path, headers):
    """Listedeki makalelerin `slug` -> `readingProgress` eşlemesi."""
    response = client.get(path, headers=headers)
    assert response.status_code == 200
    return {article["slug"]: article["readingProgress"] for article in response.json()["articles"]}


def test_every_reader_response_has_the_readers_progress(client, record_property):
    record_property("wi", "add-reading-progress#1.4")
    writer = _register(client, "writer")
    reader = _register(client)
    slug = _create(client, writer, tagList=["progress-tag"])["slug"]
    unread = _create(client, writer, "okunmamış", tagList=["progress-tag"])["slug"]
    path = f"/api/articles/{slug}"
    assert client.post("/api/profiles/writer/follow", headers=reader).status_code == 200
    assert client.post(f"/api/articles/{unread}/favorite", headers=reader).status_code == 200
    assert client.post(f"/api/articles/{unread}/read-later", headers=reader).status_code == 200
    _progress(client, slug, reader, 40)

    singles = [
        _article(client, "GET", path, reader),
        _article(client, "POST", f"{path}/favorite", reader),
        _article(client, "POST", f"{path}/read-later", reader),
    ]
    lists = [
        _listed(client, url, reader)
        for url in (
            "/api/articles",
            "/api/articles?tag=progress-tag",
            "/api/articles?author=writer",
            "/api/articles?favorited=jake",
            "/api/articles/feed",
            "/api/user/read-later",
        )
    ]
    singles += [
        _article(client, "DELETE", f"{path}/favorite", reader),
        _article(client, "DELETE", f"{path}/read-later", reader),
    ]

    assert [article["readingProgress"] for article in singles] == [40] * 5
    assert [listed[slug] for listed in lists] == [40] * 6
    assert [listed[unread] for listed in lists] == [0] * 6


def test_author_responses_have_the_authors_own_progress(client, record_property):
    record_property("wi", "add-reading-progress#1.4")
    writer = _register(client, "writer")
    reader = _register(client)
    created = _create(client, writer)
    draft = _create(client, writer, "taslak", draft=True)
    slug = created["slug"]
    path = f"/api/articles/{slug}"
    _progress(client, slug, reader, 90)

    def responses():
        return [
            _article(client, "PUT", path, writer, json={"article": {"body": "yeni"}}),
            _article(client, "POST", f"{path}/comment-lock", writer),
            _article(client, "DELETE", f"{path}/comment-lock", writer),
            _article(client, "POST", f"{path}/pin", writer),
            _article(client, "DELETE", f"{path}/pin", writer),
        ]

    before = responses()
    _progress(client, slug, writer, 30)
    after = responses()

    assert created["readingProgress"] == 0
    assert draft["readingProgress"] == 0
    assert _listed(client, "/api/articles/drafts", writer) == {draft["slug"]: 0}
    assert [article["readingProgress"] for article in before] == [0] * 5
    assert [article["readingProgress"] for article in after] == [30] * 5


@pytest.mark.parametrize("viewer", ["other", "anonymous", "bad-token"])
def test_progress_is_zero_for_everyone_but_the_owner(client, record_property, viewer):
    record_property("wi", "add-reading-progress#1.4")
    writer = _register(client, "writer")
    reader = _register(client)
    other = _register(client, "other")
    slug = _create(client, writer)["slug"]
    _progress(client, slug, reader, 40)
    headers = {"other": other, "anonymous": {}, "bad-token": {"Authorization": "Token abc.def.ghi"}}[viewer]

    assert _article(client, "GET", f"/api/articles/{slug}", headers)["readingProgress"] == 0
    assert _listed(client, "/api/articles", headers)[slug] == 0


@pytest.mark.parametrize("path", ["/api/articles?tag=progress-count", "/api/user/read-later"], ids=["all", "saved"])
def test_list_query_count_does_not_grow_with_progress(client, connection, record_property, path):
    record_property("wi", "add-reading-progress#1.4")
    writer = _register(client, "writer")
    reader = _register(client)

    def publish_read(title, value):
        slug = _create(client, writer, title, tagList=["progress-count"])["slug"]
        assert client.post(f"/api/articles/{slug}/read-later", headers=reader).status_code == 200
        _progress(client, slug, reader, value)

    def measure():
        statements = []

        def count(conn, cursor, statement, parameters, context, executemany):
            statements.append(statement)

        event.listen(connection, "before_cursor_execute", count)
        try:
            listed = _listed(client, path, reader)
        finally:
            event.remove(connection, "before_cursor_execute", count)
        return len(statements), sorted(listed.values())

    publish_read("bir", 10)
    one_count, one_values = measure()
    for title, value in (("iki", 20), ("üç", 30), ("dört", 40)):
        publish_read(title, value)

    many_count, many_values = measure()

    assert one_values == [10]
    assert many_values == [10, 20, 30, 40]
    assert many_count == one_count
