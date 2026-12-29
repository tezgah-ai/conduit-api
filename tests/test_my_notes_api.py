"""Notlarım: `GET /api/user/notes`.

Sıra ve eşzamanlılık testleri gerçekten commit edilen veriyle çalışır: her request kendi transaction'ında olur ve
kaydedilme zamanları, zaman nasıl üretilirse üretilsin, birbirinden farklıdır.
"""
import secrets
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, event, select, text

from conduit.core.database import get_engine
from conduit.main import app

PATH = "/api/user/notes"
EMPTY = {"notes": [], "notesCount": 0}
TOO_LONG = {"errors": {"q": ["is too long (maximum is 100 characters)"]}}
PASSWORD = "jakejake"


def _register(client, username="jake"):
    """Kullanıcıyı kaydeder ve `Authorization` header'ını döner."""
    user = {"username": username, "email": f"{username}@jake.jake", "password": PASSWORD}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _create(client, headers, title="makale", **fields):
    article = {"title": title, "description": "d", "body": "b", **fields}
    response = client.post("/api/articles", headers=headers, json={"article": article})
    assert response.status_code == 201
    return response.json()["article"]["slug"]


def _put(client, slug, headers, body):
    response = client.put(f"/api/articles/{slug}/note", headers=headers, json={"note": {"body": body}})
    assert response.status_code == 200
    assert response.json() == {"note": {"body": body}}


def _list(client, headers, **params):
    response = client.get(PATH, headers=headers, params=params)
    assert response.status_code == 200
    return response.json()


def _bodies(result):
    return [note["body"] for note in result["notes"]]


def _time(value):
    moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    assert moment.tzinfo is not None
    return moment


@pytest.fixture
def world(client):
    """Bir yazar ve bir okuyucu."""
    return {"writer": _register(client, "writer"), "reader": _register(client)}


def _note_on_new_articles(client, world, *bodies):
    """Her metin için yeni bir yazı açıp okuyucunun notunu yazar; `slug`'ları döner."""
    slugs = []
    for number, body in enumerate(bodies):
        slugs.append(_create(client, world["writer"], f"makale {number}"))
        _put(client, slugs[-1], world["reader"], body)
    return slugs


def _remove_committed(usernames):
    from conduit.models.article import Article
    from conduit.models.user import User

    with get_engine().begin() as conn:
        ids = list(conn.scalars(select(User.id).where(User.username.in_(usernames))))
        conn.execute(delete(Article).where(Article.author_id.in_(ids)))
        conn.execute(delete(User).where(User.id.in_(ids)))


@pytest.fixture
def committed():
    """Commit edilen veri: bir yazar, bir okuyucu ve sırayla yayımlanan `A`, `B`, `C`. Sonda silinir."""
    suffix = secrets.token_hex(6)
    usernames = (f"writer-{suffix}", f"reader-{suffix}")
    client = TestClient(app)
    try:
        writer = _register(client, usernames[0])
        data = {
            "client": client,
            "writer": writer,
            "writer_name": usernames[0],
            "reader": _register(client, usernames[1]),
        }
        for name in ("A", "B", "C"):
            data[name] = _create(client, writer, f"{suffix} {name}")
        yield data
    finally:
        _remove_committed(usernames)


def _note_in_order(committed, *names):
    for name in names:
        _put(committed["client"], committed[name], committed["reader"], f"not {name}")


def _names(committed, **params):
    """Listedeki yazıların adları (`A`, `B`, `C`) ve `notesCount`."""
    result = _list(committed["client"], committed["reader"], **params)
    return [note["article"]["title"].split()[-1] for note in result["notes"]], result["notesCount"]


# 1.2: kayıt zamanı


def test_saving_again_moves_the_note_to_the_top_with_a_later_time(committed, record_property):
    record_property("wi", "add-my-notes-page#1.2")
    client, reader = committed["client"], committed["reader"]
    _note_in_order(committed, "A", "B")
    first_time = _time(_list(client, reader)["notes"][1]["updatedAt"])

    _put(client, committed["A"], reader, "yeni metin")
    changed = _list(client, reader)["notes"][0]
    _put(client, committed["B"], reader, "not B")
    unchanged_text = _list(client, reader)["notes"][0]

    assert changed["body"] == "yeni metin"
    assert _time(changed["updatedAt"]) > first_time
    assert unchanged_text["body"] == "not B"
    assert _time(unchanged_text["updatedAt"]) > _time(changed["updatedAt"])


@pytest.mark.parametrize("new_text", ["ilk not", "yeni not"], ids=["same-text", "new-text"])
def test_saving_sets_the_time_and_keeps_the_note_response(client, session, world, record_property, new_text):
    record_property("wi", "add-my-notes-page#1.2")
    slug = _note_on_new_articles(client, world, "ilk not")[0]
    assert _list(client, world["reader"])["notesCount"] == 1
    session.execute(
        text("UPDATE article_notes SET updated_at = '2001-01-01T00:00:00Z' WHERE article_id = "
             "(SELECT id FROM articles WHERE slug = :slug)"),
        {"slug": slug},
    )
    session.commit()

    _put(client, slug, world["reader"], new_text)

    saved = _time(_list(client, world["reader"])["notes"][0]["updatedAt"])
    assert abs(datetime.now(UTC) - saved) < timedelta(minutes=5)
    single = client.get(f"/api/articles/{slug}/note", headers=world["reader"])
    assert single.json() == {"note": {"body": new_text}}


# 1.3: liste


def test_list_item_has_note_and_article_fields(client, world, record_property):
    record_property("wi", "add-my-notes-page#1.3")
    body = "  ilk satır\n<b>ikinci</b> satır  "
    slug = _create(client, world["writer"], "Başlık")
    _put(client, slug, world["reader"], body)

    result = _list(client, world["reader"])

    assert result["notesCount"] == 1
    [note] = result["notes"]
    assert note["body"] == body
    assert note["article"]["slug"] == slug
    assert note["article"]["title"] == "Başlık"
    assert note["article"]["author"]["username"] == "writer"
    assert abs(datetime.now(UTC) - _time(note["updatedAt"])) < timedelta(minutes=5)


def test_list_is_ordered_by_save_time_newest_first(committed, record_property):
    record_property("wi", "add-my-notes-page#1.3")

    _note_in_order(committed, "B", "C", "A")

    assert _names(committed) == (["A", "C", "B"], 3)


def test_equal_save_times_are_ordered_by_article_id_descending(client, session, world, record_property):
    record_property("wi", "add-my-notes-page#1.3")
    slugs = [_create(client, world["writer"], f"makale {name}") for name in ("A", "B", "C")]
    for number in (1, 2, 0):
        _put(client, slugs[number], world["reader"], "ABC"[number])
    assert _list(client, world["reader"])["notesCount"] == 3
    session.execute(text("UPDATE article_notes SET updated_at = '2001-01-01T00:00:00Z'"))
    session.commit()

    assert _bodies(_list(client, world["reader"])) == ["C", "B", "A"]


def test_list_contains_only_own_notes(client, world, record_property):
    record_property("wi", "add-my-notes-page#1.3")
    other = _register(client, "other")
    slug = _create(client, world["writer"])
    _put(client, slug, world["reader"], "okuyucunun notu")

    assert _list(client, world["writer"]) == EMPTY
    assert _list(client, other) == EMPTY

    _put(client, slug, world["writer"], "yazarın notu")

    assert _bodies(_list(client, world["reader"])) == ["okuyucunun notu"]
    assert _list(client, world["reader"])["notesCount"] == 1
    assert _bodies(_list(client, world["writer"])) == ["yazarın notu"]


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("?limit=1&offset=1", ["B"]),
        ("?limit=2", ["C", "B"]),
        ("?offset=2", ["A"]),
        ("?offset=3", []),
        ("?limit=0", []),
        ("?limit=99999999999999999999", ["C", "B", "A"]),
    ],
)
def test_list_is_paginated(committed, record_property, query, expected):
    record_property("wi", "add-my-notes-page#1.3")
    _note_in_order(committed, "A", "B", "C")

    response = committed["client"].get(f"{PATH}{query}", headers=committed["reader"])

    assert response.status_code == 200
    assert [note["body"] for note in response.json()["notes"]] == [f"not {name}" for name in expected]
    assert response.json()["notesCount"] == 3


def test_default_limit_is_twenty(client, world, record_property):
    record_property("wi", "add-my-notes-page#1.3")
    _note_on_new_articles(client, world, *(f"not {number}" for number in range(21)))

    result = _list(client, world["reader"])

    assert len(result["notes"]) == 20
    assert result["notesCount"] == 21


@pytest.mark.parametrize(
    ("query", "errors"),
    [
        ("?limit=-1", {"limit": ["is invalid"]}),
        ("?offset=abc", {"offset": ["is invalid"]}),
        ("?limit=-1&offset=abc", {"limit": ["is invalid"], "offset": ["is invalid"]}),
    ],
)
def test_invalid_pagination_is_rejected(client, world, record_property, query, errors):
    record_property("wi", "add-my-notes-page#1.3")

    response = client.get(f"{PATH}{query}", headers=world["reader"])

    assert response.status_code == 422
    assert response.json() == {"errors": errors}


@pytest.mark.parametrize(
    ("headers", "message"),
    [({}, "is missing"), ({"Authorization": "Token abc.def.ghi"}, "is invalid")],
    ids=["no-header", "bad-token"],
)
@pytest.mark.parametrize(
    "query", ["", "?limit=-1", f"?q={'a' * 101}"], ids=["valid-query", "invalid-limit", "too-long-q"]
)
def test_list_checks_identity_before_parameters(client, record_property, headers, message, query):
    record_property("wi", "add-my-notes-page#1.3")

    response = client.get(f"{PATH}{query}", headers=headers)

    assert response.status_code == 401
    assert response.json() == {"errors": {"token": [message]}}


# 1.4: silinen yazılar


def test_deleted_article_note_leaves_list_and_count_until_restored(client, world, record_property):
    record_property("wi", "add-my-notes-page#1.4")
    writer, reader = world["writer"], world["reader"]
    kept, gone = _note_on_new_articles(client, world, "kalan", "silinecek")

    assert client.delete(f"/api/articles/{gone}", headers=writer).status_code == 204

    result = _list(client, reader)
    assert _bodies(result) == ["kalan"]
    assert result["notesCount"] == 1
    # Silinen yazının notu sayfalamada yer tutmaz.
    assert _bodies(_list(client, reader, limit=1)) == ["kalan"]
    assert _list(client, reader, q="silinecek") == EMPTY

    assert client.post(f"/api/user/deleted-articles/{gone}/restore", headers=writer).status_code == 200

    result = _list(client, reader)
    assert sorted(_bodies(result)) == ["kalan", "silinecek"]
    assert result["notesCount"] == 2


@contextmanager
def _paused_after_note_read(occurrence):
    """Notları okuyan `occurrence`. sorgudan sonra request'i `release` set edilene kadar bekletir."""
    reached, release = threading.Event(), threading.Event()
    lock = threading.Lock()
    seen = []

    def pause(conn, cursor, statement, parameters, context, executemany):
        query = statement.lstrip().lower()
        if not query.startswith(("select", "with")) or "article_notes" not in query:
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


# `occurrence`: sayım ve liste ayrı sorgularsa silme ikisinin arasına ya da sonrasına düşer.
@pytest.mark.parametrize("occurrence", [1, 2], ids=["first-read", "second-read"])
@pytest.mark.parametrize("target", ["trashed", "purged", "author-account"])
def test_article_deleted_while_notes_are_read_gives_no_server_error(committed, record_property, target, occurrence):
    record_property("wi", "add-my-notes-page#1.4")
    client, writer, slug = committed["client"], committed["writer"], committed["A"]
    _note_in_order(committed, "A")

    def read():
        return TestClient(app, raise_server_exceptions=False).get(PATH, headers=committed["reader"])

    with ThreadPoolExecutor(max_workers=1) as pool:
        with _paused_after_note_read(occurrence) as (reached, release):
            pending = pool.submit(read)
            while not reached.is_set() and not pending.done():
                reached.wait(0.05)
            if target == "author-account":
                body = {"user": {"password": PASSWORD}}
                assert client.request("DELETE", "/api/user", headers=writer, json=body).status_code == 204
            else:
                assert client.delete(f"/api/articles/{slug}", headers=writer).status_code == 204
                if target == "purged":
                    path = f"/api/user/deleted-articles/{slug}"
                    assert client.delete(path, headers=writer).status_code == 204
            release.set()
            response = pending.result(timeout=30)

    assert response.status_code == 200
    assert response.json()["notesCount"] in (0, 1)
    for note in response.json()["notes"]:
        assert note["body"] == "not A"
        assert note["article"]["slug"] == slug
        assert note["article"]["title"].endswith(" A")
        assert note["article"]["author"]["username"] == committed["writer_name"]


# 1.5: arama


def test_search_requires_every_word_ignoring_case_and_matches_parts(client, world, record_property):
    record_property("wi", "add-my-notes-page#1.5")
    _note_on_new_articles(client, world, "kırmızı ElMaLar ve\narmut", "yalnız elma", "yalnız armut")

    result = _list(client, world["reader"], q="  ARMUT \t elma ")

    assert _bodies(result) == ["kırmızı ElMaLar ve\narmut"]
    assert result["notesCount"] == 1


def test_search_looks_only_at_the_note_text(client, record_property):
    record_property("wi", "add-my-notes-page#1.5")
    writer = _register(client, "zebrawriter")
    reader = _register(client)
    slug = _create(client, writer, "zebra", description="zebra", body="zebra", tagList=["zebra"])
    _put(client, slug, reader, "başka metin")

    assert _list(client, reader, q="zebra") == EMPTY


@pytest.mark.parametrize(
    ("q", "body"),
    [("%", "100% emin"), ("_", "snake_case"), ("\\", "ters\\bölü"), ("50%_", "tam 50%_ oldu")],
    ids=["percent", "underscore", "backslash", "combined"],
)
def test_search_treats_special_characters_literally(client, world, record_property, q, body):
    record_property("wi", "add-my-notes-page#1.5")
    _note_on_new_articles(client, world, body, "50ab ab")

    result = _list(client, world["reader"], q=q)

    assert _bodies(result) == [body]
    assert result["notesCount"] == 1


@pytest.mark.parametrize(
    "q",
    ["a" * 101, "ç" * 101, "a" * 50 + " " + "b" * 50],
    ids=["ascii", "non-ascii", "inner-space-counts"],
)
def test_search_rejects_text_longer_than_100_characters(client, world, record_property, q):
    record_property("wi", "add-my-notes-page#1.5")

    response = client.get(PATH, headers=world["reader"], params={"q": q})

    assert response.status_code == 422
    assert response.json() == TOO_LONG


@pytest.mark.parametrize(
    "q", ["a" * 100, "   " + "a" * 100 + "   "], ids=["exact", "surrounding-space-not-counted"]
)
def test_search_accepts_text_of_100_characters(client, world, record_property, q):
    record_property("wi", "add-my-notes-page#1.5")
    _note_on_new_articles(client, world, "a" * 100, "başka")

    assert _bodies(_list(client, world["reader"], q=q)) == ["a" * 100]


@pytest.mark.parametrize("q", ["", "   "], ids=["empty", "spaces"])
def test_blank_search_does_not_filter(client, world, record_property, q):
    record_property("wi", "add-my-notes-page#1.5")
    _note_on_new_articles(client, world, "bir", "iki")

    assert _list(client, world["reader"], q=q)["notesCount"] == 2


@pytest.mark.parametrize("q", ["\x00", "elma\x00", "elma \x00"], ids=["only", "suffix", "separate-word"])
def test_search_with_nul_character_matches_nothing(client, world, record_property, q):
    record_property("wi", "add-my-notes-page#1.5")
    _note_on_new_articles(client, world, "elma")

    assert _list(client, world["reader"], q=q) == EMPTY


def test_search_count_and_pagination_cover_matching_own_notes(committed, record_property):
    record_property("wi", "add-my-notes-page#1.5")
    client, reader = committed["client"], committed["reader"]
    _put(client, committed["A"], reader, "elma A")
    _put(client, committed["B"], reader, "armut B")
    _put(client, committed["C"], reader, "elma C")
    _put(client, committed["B"], committed["writer"], "elma yazarın")

    result = _list(client, reader, q="elma", limit=1, offset=1)

    assert _bodies(result) == ["elma A"]
    assert result["notesCount"] == 2
