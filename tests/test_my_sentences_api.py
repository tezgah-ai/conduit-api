"""Cümlelerim: `GET /api/user/sentences`.

Sıra ve eşzamanlılık testleri gerçekten commit edilen veriyle çalışır: her request kendi transaction'ında olur ve
kaydedilme zamanları birbirinden farklıdır.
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

PATH = "/api/user/sentences"
EMPTY = {"sentences": [], "sentencesCount": 0}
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


def _save(client, slug, headers, sentence):
    """Cümleyi saklar ve kaydın `id` değerini döner."""
    body = {"highlight": {"text": sentence, "occurrence": 0}}
    response = client.post(f"/api/articles/{slug}/highlights", headers=headers, json=body)
    assert response.status_code == 201
    return response.json()["highlight"]["id"]


def _list(client, headers, **params):
    response = client.get(PATH, headers=headers, params=params)
    assert response.status_code == 200
    return response.json()


def _texts(result):
    return [sentence["text"] for sentence in result["sentences"]]


def _time(value):
    moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    assert moment.tzinfo is not None
    return moment


@pytest.fixture
def world(client):
    """Bir yazar, bir okuyucu ve yazarın bir yazısı."""
    writer = _register(client, "writer")
    return {"writer": writer, "reader": _register(client), "slug": _create(client, writer)}


def _save_all(client, world, *sentences):
    """Okuyucu cümleleri yazarın yazısından saklar."""
    for sentence in sentences:
        _save(client, world["slug"], world["reader"], sentence)


def _remove_committed(usernames):
    from conduit.models.article import Article
    from conduit.models.user import User

    with get_engine().begin() as conn:
        ids = list(conn.scalars(select(User.id).where(User.username.in_(usernames))))
        conn.execute(delete(Article).where(Article.author_id.in_(ids)))
        conn.execute(delete(User).where(User.id.in_(ids)))


@pytest.fixture
def committed():
    """Commit edilen veri: bir yazar, bir okuyucu ve sırayla yayımlanan `A`, `B`. Sonda silinir."""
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
        for name in ("A", "B"):
            data[name] = _create(client, writer, f"{suffix} {name}")
        yield data
    finally:
        _remove_committed(usernames)


def _save_in_order(committed, *items):
    """`(yazı adı, cümle)` çiftlerini sırayla saklar."""
    for name, sentence in items:
        _save(committed["client"], committed[name], committed["reader"], sentence)


# 1.1: listeleme, sahiplik, sayfalama


def test_list_item_has_text_time_and_article_fields(client, world, record_property):
    record_property("wi", "add-my-sentences-page#1.1")
    sentence = "  ilk satır\n<b>ikinci</b> satır  "
    slug = _create(client, world["writer"], "Başlık")
    _save(client, slug, world["reader"], sentence)

    result = _list(client, world["reader"])

    assert result["sentencesCount"] == 1
    [item] = result["sentences"]
    assert item["text"] == sentence
    assert item["article"]["slug"] == slug
    assert item["article"]["title"] == "Başlık"
    assert item["article"]["author"]["username"] == "writer"
    assert abs(datetime.now(UTC) - _time(item["savedAt"])) < timedelta(minutes=5)


def test_list_is_ordered_by_save_time_newest_first_across_articles(committed, record_property):
    record_property("wi", "add-my-sentences-page#1.1")
    _save_in_order(committed, ("A", "bir"), ("B", "iki"), ("A", "üç"))

    result = _list(committed["client"], committed["reader"])

    assert _texts(result) == ["üç", "iki", "bir"]
    assert result["sentencesCount"] == 3
    times = [_time(item["savedAt"]) for item in result["sentences"]]
    assert times[0] > times[1] > times[2]


def test_equal_save_times_give_a_stable_order_across_pages(client, session, world, record_property):
    record_property("wi", "add-my-sentences-page#1.1")
    _save_all(client, world, "bir", "iki", "üç", "dört")
    session.execute(text("UPDATE article_highlights SET created_at = '2001-01-01T00:00:00Z'"))
    session.commit()

    whole = _texts(_list(client, world["reader"]))
    pages = [_texts(_list(client, world["reader"], limit=1, offset=offset)) for offset in range(4)]

    assert sorted(whole) == sorted(["bir", "iki", "üç", "dört"])
    assert pages == [[sentence] for sentence in whole]
    assert _texts(_list(client, world["reader"])) == whole


def test_list_contains_only_own_sentences(client, world, record_property):
    record_property("wi", "add-my-sentences-page#1.1")
    other = _register(client, "other")
    _save_all(client, world, "okuyucunun cümlesi")

    assert _list(client, world["writer"]) == EMPTY
    assert _list(client, other) == EMPTY

    _save(client, world["slug"], world["writer"], "yazarın cümlesi")

    assert _texts(_list(client, world["reader"])) == ["okuyucunun cümlesi"]
    assert _list(client, world["reader"])["sentencesCount"] == 1
    assert _texts(_list(client, world["writer"])) == ["yazarın cümlesi"]


def test_removed_sentence_leaves_the_list(client, world, record_property):
    record_property("wi", "add-my-sentences-page#1.1")
    highlight_id = _save(client, world["slug"], world["reader"], "cümle")
    assert _list(client, world["reader"])["sentencesCount"] == 1

    path = f"/api/articles/{world['slug']}/highlights/{highlight_id}"
    assert client.delete(path, headers=world["reader"]).status_code == 204

    assert _list(client, world["reader"]) == EMPTY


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
def test_list_is_paginated(committed, record_property, query, expected):
    record_property("wi", "add-my-sentences-page#1.1")
    _save_in_order(committed, ("A", "bir"), ("A", "iki"), ("B", "üç"))

    response = committed["client"].get(f"{PATH}{query}", headers=committed["reader"])

    assert response.status_code == 200
    assert _texts(response.json()) == expected
    assert response.json()["sentencesCount"] == 3


def test_default_limit_is_twenty(client, world, record_property):
    record_property("wi", "add-my-sentences-page#1.1")
    _save_all(client, world, *(f"cümle {number}" for number in range(21)))

    result = _list(client, world["reader"])

    assert len(result["sentences"]) == 20
    assert result["sentencesCount"] == 21


@pytest.mark.parametrize(
    ("query", "errors"),
    [
        ("?limit=-1", {"limit": ["is invalid"]}),
        ("?offset=abc", {"offset": ["is invalid"]}),
        ("?limit=-1&offset=abc", {"limit": ["is invalid"], "offset": ["is invalid"]}),
    ],
)
def test_invalid_pagination_is_rejected(client, world, record_property, query, errors):
    record_property("wi", "add-my-sentences-page#1.1")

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
    record_property("wi", "add-my-sentences-page#1.1")

    response = client.get(f"{PATH}{query}", headers=headers)

    assert response.status_code == 401
    assert response.json() == {"errors": {"token": [message]}}


# 1.2: silinen ve değişen yazılar


def test_deleted_article_sentences_leave_list_and_count_until_restored(client, world, record_property):
    record_property("wi", "add-my-sentences-page#1.2")
    writer, reader = world["writer"], world["reader"]
    gone = _create(client, writer, "silinecek makale")
    _save(client, world["slug"], reader, "kalan")
    _save(client, gone, reader, "giden")

    assert client.delete(f"/api/articles/{gone}", headers=writer).status_code == 204

    result = _list(client, reader)
    assert _texts(result) == ["kalan"]
    assert result["sentencesCount"] == 1
    # Silinen yazının cümlesi sayfalamada yer tutmaz.
    assert _texts(_list(client, reader, limit=1)) == ["kalan"]
    assert _list(client, reader, limit=1, offset=1) == {"sentences": [], "sentencesCount": 1}
    assert _list(client, reader, q="giden") == EMPTY

    assert client.post(f"/api/user/deleted-articles/{gone}/restore", headers=writer).status_code == 200

    result = _list(client, reader)
    assert sorted(_texts(result)) == ["giden", "kalan"]
    assert result["sentencesCount"] == 2


def test_sentence_removed_from_the_article_stays_with_current_title_and_slug(client, world, record_property):
    record_property("wi", "add-my-sentences-page#1.2")
    writer, reader = world["writer"], world["reader"]
    slug = _create(client, writer, "eski başlık", body="Saklanan cümle. Gerisi.")
    _save(client, slug, reader, "Saklanan cümle.")

    changed = {"article": {"title": "yeni başlık", "body": "Gerisi."}}
    response = client.put(f"/api/articles/{slug}", headers=writer, json=changed)
    assert response.status_code == 200
    new_slug = response.json()["article"]["slug"]
    assert new_slug != slug

    [item] = _list(client, reader)["sentences"]
    assert item["text"] == "Saklanan cümle."
    assert item["article"]["title"] == "yeni başlık"
    assert item["article"]["slug"] == new_slug


# 1.3: arama


def test_search_requires_every_word_ignoring_case_and_matches_parts(client, world, record_property):
    record_property("wi", "add-my-sentences-page#1.3")
    _save_all(client, world, "kırmızı ElMaLar ve\narmut", "yalnız elma", "yalnız armut")

    result = _list(client, world["reader"], q="  ARMUT \t elma ")

    assert _texts(result) == ["kırmızı ElMaLar ve\narmut"]
    assert result["sentencesCount"] == 1


def test_search_looks_only_at_the_sentence_text(client, record_property):
    record_property("wi", "add-my-sentences-page#1.3")
    writer = _register(client, "zebrawriter")
    reader = _register(client)
    slug = _create(client, writer, "zebra", description="zebra", body="zebra", tagList=["zebra"])
    _save(client, slug, reader, "başka metin")
    assert _list(client, reader)["sentencesCount"] == 1

    assert _list(client, reader, q="zebra") == EMPTY


@pytest.mark.parametrize(
    ("q", "sentence"),
    [("%", "100% emin"), ("_", "snake_case"), ("\\", "ters\\bölü"), ("50%_", "tam 50%_ oldu")],
    ids=["percent", "underscore", "backslash", "combined"],
)
def test_search_treats_special_characters_literally(client, world, record_property, q, sentence):
    record_property("wi", "add-my-sentences-page#1.3")
    _save_all(client, world, sentence, "50ab ab")

    result = _list(client, world["reader"], q=q)

    assert _texts(result) == [sentence]
    assert result["sentencesCount"] == 1


@pytest.mark.parametrize(
    "q",
    ["a" * 101, "ç" * 101, "a" * 50 + " " + "b" * 50],
    ids=["ascii", "non-ascii", "inner-space-counts"],
)
def test_search_rejects_text_longer_than_100_characters(client, world, record_property, q):
    record_property("wi", "add-my-sentences-page#1.3")

    response = client.get(PATH, headers=world["reader"], params={"q": q})

    assert response.status_code == 422
    assert response.json() == TOO_LONG


@pytest.mark.parametrize(
    "q", ["a" * 100, "   " + "a" * 100 + "   "], ids=["exact", "surrounding-space-not-counted"]
)
def test_search_accepts_text_of_100_characters(client, world, record_property, q):
    record_property("wi", "add-my-sentences-page#1.3")
    _save_all(client, world, "a" * 100, "başka")

    assert _texts(_list(client, world["reader"], q=q)) == ["a" * 100]


@pytest.mark.parametrize("q", ["", "   "], ids=["empty", "spaces"])
def test_blank_search_does_not_filter(client, world, record_property, q):
    record_property("wi", "add-my-sentences-page#1.3")
    _save_all(client, world, "bir", "iki")

    assert _list(client, world["reader"], q=q)["sentencesCount"] == 2


@pytest.mark.parametrize("q", ["\x00", "elma\x00", "elma \x00"], ids=["only", "suffix", "separate-word"])
def test_search_with_nul_character_matches_nothing(client, world, record_property, q):
    record_property("wi", "add-my-sentences-page#1.3")
    _save_all(client, world, "elma")

    assert _list(client, world["reader"], q=q) == EMPTY


def test_search_count_and_pagination_cover_matching_own_sentences(committed, record_property):
    record_property("wi", "add-my-sentences-page#1.3")
    client, reader = committed["client"], committed["reader"]
    _save_in_order(committed, ("A", "elma bir"), ("A", "armut"), ("B", "elma iki"))
    _save(client, committed["B"], committed["writer"], "elma yazarın")

    result = _list(client, reader, q="elma", limit=1, offset=1)

    assert _texts(result) == ["elma bir"]
    assert result["sentencesCount"] == 2


# 1.4: okuma sırasında silme


@contextmanager
def _paused_after_sentence_read(occurrence):
    """Cümleleri okuyan `occurrence`. sorgudan sonra request'i `release` set edilene kadar bekletir."""
    reached, release = threading.Event(), threading.Event()
    lock = threading.Lock()
    seen = []

    def pause(conn, cursor, statement, parameters, context, executemany):
        query = statement.lstrip().lower()
        if not query.startswith(("select", "with")) or "article_highlights" not in query:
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
def test_article_deleted_while_sentences_are_read_gives_no_server_error(
    committed, record_property, target, occurrence
):
    record_property("wi", "add-my-sentences-page#1.4")
    client, writer, slug = committed["client"], committed["writer"], committed["A"]
    _save_in_order(committed, ("A", "cümle A"))

    def read():
        return TestClient(app, raise_server_exceptions=False).get(PATH, headers=committed["reader"])

    with ThreadPoolExecutor(max_workers=1) as pool:
        with _paused_after_sentence_read(occurrence) as (reached, release):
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
    assert response.json()["sentencesCount"] in (0, 1)
    for item in response.json()["sentences"]:
        assert item["text"] == "cümle A"
        assert item["article"]["slug"] == slug
        assert item["article"]["title"].endswith(" A")
        assert item["article"]["author"]["username"] == committed["writer_name"]


# 1.5: listeleme, sahiplik, silinen yazı ve arama birlikte


def test_search_covers_only_own_sentences_of_existing_articles(client, world, record_property):
    record_property("wi", "add-my-sentences-page#1.5")
    writer, reader = world["writer"], world["reader"]
    gone = _create(client, writer, "silinecek makale")
    _save(client, world["slug"], reader, "elma kalan")
    _save(client, gone, reader, "elma giden")
    _save(client, world["slug"], writer, "elma yazarın")
    assert client.delete(f"/api/articles/{gone}", headers=writer).status_code == 204

    result = _list(client, reader, q="elma")

    assert _texts(result) == ["elma kalan"]
    assert result["sentencesCount"] == 1
