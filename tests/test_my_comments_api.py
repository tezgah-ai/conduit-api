"""Yorumlarım: `GET /api/user/comments`.

Eşzamanlılık testleri gerçekten commit edilen veriyle çalışır: her request kendi transaction'ında olur.
"""
import re
import secrets
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, event, select, text

from conduit.core.database import get_engine
from conduit.main import app

PATH = "/api/user/comments"
EMPTY = {"comments": [], "commentsCount": 0}
PASSWORD = "jakejake"


def _register(client, username="jake"):
    """Kullanıcıyı kaydeder ve `Authorization` header'ını döner."""
    user = {"username": username, "email": f"{username}@jake.jake", "password": PASSWORD}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _create(client, headers, title="makale"):
    article = {"title": title, "description": "d", "body": "b"}
    response = client.post("/api/articles", headers=headers, json={"article": article})
    assert response.status_code == 201
    return response.json()["article"]["slug"]


def _comment(client, slug, headers, body):
    """Yorumu yazar ve dönen `comment` nesnesini döner."""
    response = client.post(f"/api/articles/{slug}/comments", headers=headers, json={"comment": {"body": body}})
    assert response.status_code == 201
    return response.json()["comment"]


def _reply(client, slug, headers, parent_id, body):
    path = f"/api/articles/{slug}/comments/{parent_id}/replies"
    response = client.post(path, headers=headers, json={"comment": {"body": body}})
    assert response.status_code == 201
    return response.json()["comment"]


def _list(client, headers, **params):
    response = client.get(PATH, headers=headers, params=params)
    assert response.status_code == 200
    return response.json()


def _bodies(result):
    return [comment["body"] for comment in result["comments"]]


def _time(value):
    moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    assert moment.tzinfo is not None
    return moment


@pytest.fixture
def world(client):
    """Bir yazar, bir okuyucu ve yazarın bir yazısı."""
    writer = _register(client, "writer")
    return {"writer": writer, "reader": _register(client), "slug": _create(client, writer)}


def _comment_all(client, world, *bodies):
    """Okuyucu yorumları sırayla yazarın yazısına yazar."""
    return [_comment(client, world["slug"], world["reader"], body) for body in bodies]


def _set_created_at(session, comment, moment):
    session.execute(
        text("UPDATE comments SET created_at = :moment WHERE id = :id"), {"moment": moment, "id": comment["id"]}
    )
    session.commit()


# 1.1: listeleme, sahiplik, sıra, sayfalama, kimlik


def test_list_item_has_comment_and_article_fields(client, world, record_property):
    record_property("wi", "add-my-comments-page#1.1")
    body = "ilk satır\n<b>ikinci</b> satır"
    slug = _create(client, world["writer"], "Başlık")
    created = _comment(client, slug, world["reader"], body)

    result = _list(client, world["reader"])

    assert result["commentsCount"] == 1
    [item] = result["comments"]
    assert item["id"] == created["id"]
    assert item["body"] == created["body"]
    assert item["createdAt"] == created["createdAt"]
    assert item["hidden"] is False
    assert item["article"]["slug"] == slug
    assert item["article"]["title"] == "Başlık"
    assert item["article"]["author"]["username"] == "writer"


def test_list_contains_comments_and_replies_newest_first(client, world, record_property):
    record_property("wi", "add-my-comments-page#1.1")
    writer, reader = world["writer"], world["reader"]
    first = _create(client, writer, "A")
    second = _create(client, writer, "B")
    third = _create(client, writer, "C")
    _comment(client, first, reader, "bir")
    parent = _comment(client, second, writer, "yazarın yorumu")
    _reply(client, second, reader, parent["id"], "cevap")
    _comment(client, third, reader, "üç")

    result = _list(client, reader)

    assert _bodies(result) == ["üç", "cevap", "bir"]
    assert [item["article"]["title"] for item in result["comments"]] == ["C", "B", "A"]
    assert result["commentsCount"] == 3
    times = [_time(item["createdAt"]) for item in result["comments"]]
    assert times == sorted(times, reverse=True)


def test_list_is_ordered_by_creation_time_not_by_id_or_edit(client, session, world, record_property):
    record_property("wi", "add-my-comments-page#1.1")
    first, second, third = _comment_all(client, world, "bir", "iki", "üç")
    _set_created_at(session, first, "2003-01-01T00:00:00Z")
    _set_created_at(session, second, "2001-01-01T00:00:00Z")
    _set_created_at(session, third, "2002-01-01T00:00:00Z")
    path = f"/api/articles/{world['slug']}/comments/{second['id']}"
    edited = client.put(path, headers=world["reader"], json={"comment": {"body": "iki yeni"}})
    assert edited.status_code == 200

    assert _bodies(_list(client, world["reader"])) == ["bir", "üç", "iki yeni"]


def test_equal_creation_times_are_ordered_by_id_descending(client, session, world, record_property):
    record_property("wi", "add-my-comments-page#1.1")
    created = _comment_all(client, world, "bir", "iki", "üç")
    for number in (1, 2, 0):
        _set_created_at(session, created[number], "2001-01-01T00:00:00Z")

    assert _bodies(_list(client, world["reader"])) == ["üç", "iki", "bir"]
    pages = [_bodies(_list(client, world["reader"], limit=1, offset=offset)) for offset in range(3)]
    assert pages == [["üç"], ["iki"], ["bir"]]


def test_list_contains_only_own_comments(client, world, record_property):
    record_property("wi", "add-my-comments-page#1.1")
    writer, reader, slug = world["writer"], world["reader"], world["slug"]
    other = _register(client, "other")
    own = _comment(client, slug, reader, "okuyucunun yorumu")

    assert _list(client, writer) == EMPTY
    assert _list(client, other) == EMPTY

    _reply(client, slug, writer, own["id"], "yazarın cevabı")

    assert _bodies(_list(client, reader)) == ["okuyucunun yorumu"]
    assert _list(client, reader)["commentsCount"] == 1
    assert _bodies(_list(client, writer)) == ["yazarın cevabı"]
    assert _list(client, other) == EMPTY


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("?limit=1&offset=1", ["iki"]),
        ("?limit=2", ["üç", "iki"]),
        ("?offset=2", ["bir"]),
        ("?offset=3", []),
        ("?limit=0", []),
        ("?limit=99999999999999999999", ["üç", "iki", "bir"]),
    ],
)
def test_list_is_paginated(client, world, record_property, query, expected):
    record_property("wi", "add-my-comments-page#1.1")
    _comment_all(client, world, "bir", "iki", "üç")

    response = client.get(f"{PATH}{query}", headers=world["reader"])

    assert response.status_code == 200
    assert _bodies(response.json()) == expected
    assert response.json()["commentsCount"] == 3


def test_default_limit_is_twenty(client, world, record_property):
    record_property("wi", "add-my-comments-page#1.1")
    _comment_all(client, world, *(f"yorum {number}" for number in range(21)))

    result = _list(client, world["reader"])

    assert len(result["comments"]) == 20
    assert result["commentsCount"] == 21


@pytest.mark.parametrize(
    ("query", "errors"),
    [
        ("?limit=-1", {"limit": ["is invalid"]}),
        ("?offset=abc", {"offset": ["is invalid"]}),
        ("?limit=-1&offset=abc", {"limit": ["is invalid"], "offset": ["is invalid"]}),
    ],
)
def test_invalid_pagination_is_rejected(client, world, record_property, query, errors):
    record_property("wi", "add-my-comments-page#1.1")

    response = client.get(f"{PATH}{query}", headers=world["reader"])

    assert response.status_code == 422
    assert response.json() == {"errors": errors}


@pytest.mark.parametrize(
    ("headers", "message"),
    [({}, "is missing"), ({"Authorization": "Token abc.def.ghi"}, "is invalid")],
    ids=["no-header", "bad-token"],
)
@pytest.mark.parametrize("query", ["", "?limit=-1&offset=abc"], ids=["valid-query", "invalid-query"])
def test_list_checks_identity_before_parameters(client, record_property, headers, message, query):
    record_property("wi", "add-my-comments-page#1.1")

    response = client.get(f"{PATH}{query}", headers=headers)

    assert response.status_code == 401
    assert response.json() == {"errors": {"token": [message]}}


# 1.2: silinmiş ve yayımlanmamış makaleler, gizli yorumlar


def test_deleted_article_comments_leave_list_and_count_until_restored(client, world, record_property):
    record_property("wi", "add-my-comments-page#1.2")
    writer, reader = world["writer"], world["reader"]
    gone = _create(client, writer, "silinecek makale")
    _comment(client, world["slug"], reader, "kalan")
    _comment(client, gone, reader, "giden")

    assert client.delete(f"/api/articles/{gone}", headers=writer).status_code == 204

    result = _list(client, reader)
    assert _bodies(result) == ["kalan"]
    assert result["commentsCount"] == 1
    # Silinen yazının yorumu sayfalamada yer tutmaz.
    assert _bodies(_list(client, reader, limit=1)) == ["kalan"]
    assert _list(client, reader, limit=1, offset=1) == {"comments": [], "commentsCount": 1}

    assert client.post(f"/api/user/deleted-articles/{gone}/restore", headers=writer).status_code == 200

    result = _list(client, reader)
    assert _bodies(result) == ["giden", "kalan"]
    assert result["commentsCount"] == 2


def test_unpublished_article_comments_are_not_listed(client, session, world, record_property):
    record_property("wi", "add-my-comments-page#1.2")
    writer, reader = world["writer"], world["reader"]
    draft = _create(client, writer, "taslağa dönen")
    _comment(client, world["slug"], reader, "kalan")
    _comment(client, draft, reader, "taslaktaki")
    _comment(client, draft, writer, "yazarın taslaktaki yorumu")
    # Yayımlanmış yazıyı taslağa döndüren bir endpoint yok; durum doğrudan veritabanında kurulur.
    session.execute(text("UPDATE articles SET draft = true WHERE slug = :slug"), {"slug": draft})
    session.commit()

    result = _list(client, reader)

    assert _bodies(result) == ["kalan"]
    assert result["commentsCount"] == 1
    assert _list(client, writer) == EMPTY


def test_hidden_comment_stays_in_own_list_marked_hidden(client, world, record_property):
    record_property("wi", "add-my-comments-page#1.2")
    hidden, _ = _comment_all(client, world, "gizlenecek", "açık")
    path = f"/api/articles/{world['slug']}/comments/{hidden['id']}/hide"
    assert client.post(path, headers=world["writer"]).status_code == 200

    result = _list(client, world["reader"])

    assert [(item["body"], item["hidden"]) for item in result["comments"]] == [("açık", False), ("gizlenecek", True)]
    assert result["commentsCount"] == 2
    assert _list(client, world["writer"]) == EMPTY


# 1.3: sorgu sayısı ve okuma sırasında silme


def _count_reads(connection, client, headers):
    """Bir liste isteğinde çalışan okuma sorgularının sayısı ve cevap."""
    reads = []

    def count(conn, cursor, statement, parameters, context, executemany):
        if statement.lstrip().lower().startswith(("select", "with")):
            reads.append(statement)

    event.listen(connection, "before_cursor_execute", count)
    try:
        result = _list(client, headers)
    finally:
        event.remove(connection, "before_cursor_execute", count)
    return len(reads), result


def test_query_count_does_not_grow_with_the_number_of_comments(client, connection, record_property):
    record_property("wi", "add-my-comments-page#1.3")
    reader = _register(client)

    def comment_on_new_article(number):
        """Her yorum ayrı bir yazarın ayrı yazısındadır."""
        writer = _register(client, f"writer{number}")
        _comment(client, _create(client, writer, f"makale {number}"), reader, f"yorum {number}")

    comment_on_new_article(0)
    one, result = _count_reads(connection, client, reader)
    assert result["commentsCount"] == 1
    for number in range(1, 6):
        comment_on_new_article(number)

    many, result = _count_reads(connection, client, reader)

    assert len(result["comments"]) == 6
    assert many == one


def _remove_committed(usernames):
    from conduit.models.article import Article
    from conduit.models.user import User

    with get_engine().begin() as conn:
        ids = list(conn.scalars(select(User.id).where(User.username.in_(usernames))))
        conn.execute(delete(Article).where(Article.author_id.in_(ids)))
        conn.execute(delete(User).where(User.id.in_(ids)))


@pytest.fixture
def committed():
    """Commit edilen veri: bir yazar, bir okuyucu, bir yazı ve okuyucunun yorumu. Sonda silinir."""
    suffix = secrets.token_hex(6)
    usernames = (f"writer-{suffix}", f"reader-{suffix}")
    client = TestClient(app)
    try:
        writer = _register(client, usernames[0])
        reader = _register(client, usernames[1])
        slug = _create(client, writer, f"{suffix} A")
        yield {
            "client": client,
            "writer": writer,
            "writer_name": usernames[0],
            "reader": reader,
            "slug": slug,
            "comment": _comment(client, slug, reader, "yorum A"),
        }
    finally:
        _remove_committed(usernames)


@contextmanager
def _paused_after_comment_read(occurrence):
    """Yorumları okuyan `occurrence`. sorgudan sonra request'i `release` set edilene kadar bekletir."""
    reached, release = threading.Event(), threading.Event()
    lock = threading.Lock()
    seen = []

    def pause(conn, cursor, statement, parameters, context, executemany):
        query = statement.lstrip().lower()
        if not query.startswith(("select", "with")) or not re.search(r"\b(from|join)\s+comments\b", query):
            return
        with lock:
            seen.append(query)
            if len(seen) != occurrence:
                return
        reached.set()
        release.wait(15)

    engine = get_engine()
    event.listen(engine, "after_cursor_execute", pause)
    try:
        yield reached, release
    finally:
        release.set()
        event.remove(engine, "after_cursor_execute", pause)


def _delete_target(committed, target):
    client, writer, slug = committed["client"], committed["writer"], committed["slug"]
    body = {"user": {"password": PASSWORD}}
    if target == "comment":
        path = f"/api/articles/{slug}/comments/{committed['comment']['id']}"
        assert client.delete(path, headers=committed["reader"]).status_code == 204
    elif target in ("author-account", "own-account"):
        headers = writer if target == "author-account" else committed["reader"]
        assert client.request("DELETE", "/api/user", headers=headers, json=body).status_code == 204
    else:
        assert client.delete(f"/api/articles/{slug}", headers=writer).status_code == 204
        if target == "purged":
            assert client.delete(f"/api/user/deleted-articles/{slug}", headers=writer).status_code == 204


# `occurrence`: sayım ve liste ayrı sorgularsa silme ikisinin arasına ya da sonrasına düşer.
@pytest.mark.parametrize("occurrence", [1, 2], ids=["first-read", "second-read"])
@pytest.mark.parametrize("target", ["comment", "trashed", "purged", "author-account", "own-account"])
def test_deletion_while_comments_are_read_gives_no_server_error(committed, record_property, target, occurrence):
    record_property("wi", "add-my-comments-page#1.3")

    def read():
        return TestClient(app, raise_server_exceptions=False).get(PATH, headers=committed["reader"])

    with ThreadPoolExecutor(max_workers=1) as pool:
        with _paused_after_comment_read(occurrence) as (reached, release):
            pending = pool.submit(read)
            while not reached.is_set() and not pending.done():
                reached.wait(0.05)
            _delete_target(committed, target)
            release.set()
            response = pending.result(timeout=30)

    # Kendi hesabı silinen istek, silmeden sonra gelen bir isteğin cevabını da verebilir.
    assert response.status_code in ((200, 401) if target == "own-account" else (200,))
    if response.status_code == 200:
        assert response.json()["commentsCount"] in (0, 1)
        for item in response.json()["comments"]:
            assert item["body"] == "yorum A"
            assert item["article"]["slug"] == committed["slug"]
            assert item["article"]["title"].endswith(" A")
            assert item["article"]["author"]["username"] == committed["writer_name"]


# 1.4: sıra, sayfalama, yetki, gizli ve silinmiş durumları birlikte


def test_count_and_pages_cover_only_own_visible_comments(client, world, record_property):
    record_property("wi", "add-my-comments-page#1.4")
    writer, reader, slug = world["writer"], world["reader"], world["slug"]
    gone = _create(client, writer, "silinecek makale")
    _, hidden, removed = _comment_all(client, world, "eski", "gizli", "silinen yorum")
    _comment(client, gone, reader, "silinen yazıdaki")
    _comment(client, slug, writer, "yazarın yorumu")
    _comment(client, slug, reader, "yeni")
    comments = f"/api/articles/{slug}/comments"
    assert client.post(f"{comments}/{hidden['id']}/hide", headers=writer).status_code == 200
    assert client.delete(f"{comments}/{removed['id']}", headers=writer).status_code == 204
    assert client.delete(f"/api/articles/{gone}", headers=writer).status_code == 204

    pages = [_list(client, reader, limit=2, offset=offset) for offset in (0, 2)]

    assert [_bodies(page) for page in pages] == [["yeni", "gizli"], ["eski"]]
    assert [page["commentsCount"] for page in pages] == [3, 3]
