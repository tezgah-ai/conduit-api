"""Başlık değişince `slug` yenilenmesi ve eski `slug`'ların aynı makaleye çözülmesi."""
import os
import secrets
import subprocess
import sys
import threading
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import contextmanager
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, delete, event, make_url, select, text
from sqlalchemy.orm import Session

from conduit.core.config import database_url
from conduit.core.database import get_engine
from conduit.main import app

ROOT = Path(__file__).resolve().parents[1]
# Eski `slug` tablosundan önceki son revision.
BEFORE_HISTORY = "0011"
NOT_FOUND = {"errors": {"article": ["not found"]}}
FORBIDDEN = {"errors": {"article": ["forbidden"]}}


def _register(client, username="jake"):
    user = {"username": username, "email": f"{username}@jake.jake", "password": "jakejake"}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _create(client, headers, title, **fields):
    article = {"title": title, "description": "d", "body": "b", **fields}
    response = client.post("/api/articles", headers=headers, json={"article": article})
    assert response.status_code == 201
    return response.json()["article"]


def _put(client, headers, slug, **article):
    return client.put(f"/api/articles/{slug}", headers=headers, json={"article": article})


def _update(client, headers, slug, **article):
    response = _put(client, headers, slug, **article)
    assert response.status_code == 200
    return response.json()["article"]


def _rename(client, headers, slug, title):
    """Başlığı değiştirir, `slug`'ın da yenilendiğini doğrular ve yeni `slug`'ı döner."""
    renamed = _update(client, headers, slug, title=title)["slug"]
    assert renamed != slug
    return renamed


def _read(client, slug, headers=None):
    response = client.get(f"/api/articles/{slug}", headers=headers or {})
    assert response.status_code == 200
    return response.json()["article"]


# 1.1: tek kayıt tablosu, migration ve cascade


@pytest.fixture
def scratch() -> Iterator[str]:
    """Boş, geçici bir schema'ya bağlanan veritabanı adresi."""
    schema = f"slug_history_migration_{secrets.token_hex(4)}"
    admin = create_engine(database_url())
    with admin.begin() as conn:
        conn.execute(text(f"CREATE SCHEMA {schema}"))
    url = make_url(database_url()).update_query_dict({"options": f"-csearch_path={schema}"})
    try:
        yield url.render_as_string(hide_password=False)
    finally:
        with admin.begin() as conn:
            conn.execute(text(f"DROP SCHEMA {schema} CASCADE"))
        admin.dispose()


def _upgrade(url, revision):
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", revision],
        cwd=ROOT,
        env={**os.environ, "DATABASE_URL": url},
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr


def test_migration_keeps_existing_slugs_resolvable_and_reserved(scratch, record_property):
    record_property("wi", "update-slug-on-title-change#1.1")
    from conduit.models.user import User
    from conduit.services.articles import create, get, update

    _upgrade(scratch, BEFORE_HISTORY)
    engine = create_engine(scratch)
    try:
        with engine.begin() as conn:
            author_id = conn.execute(
                text(
                    "INSERT INTO users (username, email, password_hash) "
                    "VALUES ('migration', 'migration@jake.jake', 'x') RETURNING id"
                )
            ).scalar_one()
            for slug, draft in [("eski-baslik", False), ("eski-taslak", True)]:
                conn.execute(
                    text(
                        "INSERT INTO articles "
                        "(slug, title, description, body, tag_list, draft, author_id, created_at, updated_at) "
                        "VALUES (:slug, :slug, 'd', 'b', '{}', :draft, :author_id, now(), now())"
                    ),
                    {"slug": slug, "draft": draft, "author_id": author_id},
                )

        _upgrade(scratch, "head")

        with Session(engine) as session:
            author = session.get(User, author_id)
            for old, title, new in [
                ("eski-baslik", "Yeni başlık", "yeni-baslik"),
                ("eski-taslak", "Yeni taslak", "yeni-taslak"),
            ]:
                article = get(session, old, author)
                article_id = article.id
                assert update(session, article, {"article": {"title": title}}).slug == new
                assert get(session, old, author).id == article_id

            other = create(session, author, {"article": {"title": "Eski başlık", "description": "d", "body": "b"}})
            assert other.slug.startswith("eski-baslik-")
    finally:
        engine.dispose()


@pytest.mark.parametrize("how", ["api", "database"])
def test_deleting_article_frees_all_its_slugs(client, connection, record_property, how):
    record_property("wi", "update-slug-on-title-change#1.1")
    from conduit.models.article import Article

    headers = _register(client)
    first = _create(client, headers, "Silinecek ilk")["slug"]
    second = _rename(client, headers, first, "Silinecek son")

    if how == "api":
        assert client.delete(f"/api/articles/{second}", headers=headers).status_code == 204
        # `slug`'lar ancak kalıcı silmede serbest kalır.
        assert client.delete(f"/api/user/deleted-articles/{second}", headers=headers).status_code == 204
    else:
        # Kayıtları veritabanı siler (cascade); uygulama kodu çalışmaz.
        connection.execute(delete(Article).where(Article.slug == second))

    assert client.get(f"/api/articles/{first}").status_code == 404
    assert client.get(f"/api/articles/{second}").status_code == 404
    assert _create(client, headers, "Silinecek ilk")["slug"] == first
    assert _create(client, headers, "Silinecek son")["slug"] == second


# 1.2: eski `slug` ile okuma, görünürlük ve yetki


def test_every_old_slug_returns_article_with_current_slug(client, record_property):
    record_property("wi", "update-slug-on-title-change#1.2")
    headers = _register(client)
    first = _create(client, headers, "Birinci ad")["slug"]
    second = _rename(client, headers, first, "İkinci ad")
    third = _rename(client, headers, second, "Üçüncü ad")

    current = _read(client, third)

    assert current["slug"] == third
    assert _read(client, first) == current
    assert _read(client, second) == current


def test_old_slug_of_published_article_keeps_author_checks(client, record_property):
    record_property("wi", "update-slug-on-title-change#1.2")
    headers = _register(client)
    other = _register(client, "other")
    old = _create(client, headers, "Yetki eski")["slug"]
    new = _rename(client, headers, old, "Yetki yeni")
    before = _read(client, new)

    responses = [
        _put(client, other, old, title="Ele geçirilen"),
        client.delete(f"/api/articles/{old}", headers=other),
    ]

    assert [(r.status_code, r.json()) for r in responses] == [(403, FORBIDDEN)] * 2
    assert _put(client, {}, old, body="x").status_code == 401
    assert _read(client, old) == before


def test_old_slug_of_draft_is_visible_only_to_author(client, record_property):
    record_property("wi", "update-slug-on-title-change#1.2")
    headers = _register(client)
    other = _register(client, "other")
    old = _create(client, headers, "Taslak eski", draft=True)["slug"]
    new = _rename(client, headers, old, "Taslak yeni")

    hidden = [
        client.get(f"/api/articles/{old}"),
        client.get(f"/api/articles/{old}", headers=other),
        _put(client, other, old, body="x"),
        client.delete(f"/api/articles/{old}", headers=other),
        # Taslak favori ve yorum almaz; yazarı için de.
        client.post(f"/api/articles/{old}/favorite", headers=headers),
        client.get(f"/api/articles/{old}/comments", headers=headers),
    ]

    assert [(r.status_code, r.json()) for r in hidden] == [(404, NOT_FOUND)] * len(hidden)
    assert _read(client, old, headers)["slug"] == new


def test_comment_and_favorite_addresses_work_with_old_slug(client, record_property):
    record_property("wi", "update-slug-on-title-change#1.2")
    headers = _register(client)
    reader = _register(client, "reader")
    old = _create(client, headers, "Alt adres eski")["slug"]
    new = _rename(client, headers, old, "Alt adres yeni")
    comments = f"/api/articles/{old}/comments"

    created = client.post(comments, headers=reader, json={"comment": {"body": "ilk"}})
    assert created.status_code == 201
    comment = f"{comments}/{created.json()['comment']['id']}"

    assert client.put(comment, headers=reader, json={"comment": {"body": "yeni"}}).status_code == 200
    assert client.post(f"{comment}/hide", headers=headers).status_code == 200
    assert client.delete(f"{comment}/hide", headers=headers).status_code == 200
    listed = client.get(f"/api/articles/{new}/comments").json()
    assert [item["body"] for item in listed["comments"]] == ["yeni"]
    assert client.get(comments).json() == listed
    assert client.delete(comment, headers=reader).status_code == 204
    assert client.get(f"/api/articles/{new}/comments").json() == {"comments": []}

    favorited = client.post(f"/api/articles/{old}/favorite", headers=reader)
    assert favorited.status_code == 200
    assert (favorited.json()["article"]["slug"], favorited.json()["article"]["favoritesCount"]) == (new, 1)
    unfavorited = client.delete(f"/api/articles/{old}/favorite", headers=reader)
    assert unfavorited.status_code == 200
    assert (unfavorited.json()["article"]["slug"], unfavorited.json()["article"]["favoritesCount"]) == (new, 0)


def test_author_can_update_and_delete_with_old_slug(client, record_property):
    record_property("wi", "update-slug-on-title-change#1.2")
    headers = _register(client)
    old = _create(client, headers, "Yazar eski")["slug"]
    new = _rename(client, headers, old, "Yazar yeni")

    updated = _update(client, headers, old, body="yeni gövde")

    assert (updated["slug"], updated["body"]) == (new, "yeni gövde")
    assert client.delete(f"/api/articles/{old}", headers=headers).status_code == 204
    assert client.get(f"/api/articles/{new}").status_code == 404


# 1.3: `slug`'ın ne zaman ve neye yenilendiği


@pytest.mark.parametrize(
    ("title", "same_slug_title"),
    [("Dragons", "  DRAGONS!  "), ("u" * 100 + " ilk", "u" * 100 + " son")],
    ids=["punctuation-and-case", "beyond-length-limit"],
)
def test_slug_is_kept_while_title_produces_same_text(client, record_property, title, same_slug_title):
    record_property("wi", "update-slug-on-title-change#1.3")
    headers = _register(client)
    _create(client, headers, title)
    # İkinci makalenin `slug`'ı ek almıştır; yeniden üretilseydi değişirdi.
    slug = _create(client, headers, title)["slug"]

    assert _update(client, headers, slug, title=same_slug_title)["slug"] == slug
    assert _rename(client, headers, slug, "Bambaşka") == "bambaska"


def test_article_takes_back_its_own_old_slugs(client, record_property):
    record_property("wi", "update-slug-on-title-change#1.3")
    headers = _register(client)
    first = _create(client, headers, "Gidiş")["slug"]
    second = _rename(client, headers, first, "Dönüş")

    assert _rename(client, headers, second, "Gidiş") == first
    assert _rename(client, headers, first, "Dönüş") == second
    assert _read(client, first)["slug"] == second


@pytest.mark.parametrize("renamed_again", [False, True], ids=["current-slug", "old-slug"])
def test_new_title_never_takes_another_articles_slug(client, record_property, renamed_again):
    record_property("wi", "update-slug-on-title-change#1.3")
    headers = _register(client)
    taken = _create(client, headers, "Kapılmış ad")
    if renamed_again:
        _rename(client, headers, taken["slug"], "Sonraki ad")
    slug = _create(client, headers, "Öteki makale")["slug"]

    renamed = _rename(client, headers, slug, "Kapılmış ad")

    assert renamed.startswith("kapilmis-ad-")
    assert _read(client, taken["slug"])["title"] == ("Sonraki ad" if renamed_again else "Kapılmış ad")
    assert _read(client, slug)["slug"] == renamed


@pytest.mark.parametrize(
    ("title", "prefix"),
    [("Feed", "feed-"), ("Drafts", "drafts-"), ("!!!", "article")],
    ids=["feed", "drafts", "unreadable"],
)
def test_new_slug_follows_creation_rules(client, record_property, title, prefix):
    record_property("wi", "update-slug-on-title-change#1.3")
    headers = _register(client)
    slug = _create(client, headers, "Sıradan ad")["slug"]

    renamed = _rename(client, headers, slug, title)

    assert renamed.startswith(prefix)
    assert _read(client, renamed)["title"] == title


def test_rejected_update_does_not_reserve_a_slug(client, record_property):
    record_property("wi", "update-slug-on-title-change#1.3")
    headers = _register(client)
    old = _create(client, headers, "Kabul eski")["slug"]
    new = _rename(client, headers, old, "Kabul yeni")

    response = _put(client, headers, new, title="Reddedilen", description="")

    assert response.status_code == 422
    assert client.get("/api/articles/reddedilen").status_code == 404
    assert _read(client, old)["slug"] == new


# 1.4: aynı anda gelen istekler


def _call(method, path, **kwargs):
    """Her request kendi veritabanı bağlantısını kullanır; sunucu hatası status olarak döner."""
    return TestClient(app, raise_server_exceptions=False).request(method, path, **kwargs)


@pytest.fixture
def committed():
    """Gerçekten commit edilen bir kullanıcı; makaleleriyle birlikte sonda silinir."""
    from conduit.models.article import Article
    from conduit.models.user import User

    suffix = secrets.token_hex(6)
    username = f"slug-{suffix}"
    try:
        yield {"suffix": suffix, "headers": _register(TestClient(app), username)}
    finally:
        with get_engine().begin() as conn:
            author = select(User.id).where(User.username == username)
            conn.execute(delete(Article).where(Article.author_id.in_(author)))
            conn.execute(delete(User).where(User.username == username))


def _is_write(statement):
    statement = statement.lstrip().upper()
    # Zamanı gelen makaleleri yayımlayan sorgu her okumadan önce çalışır; isteğin kendi yazması değildir.
    return statement.startswith(("INSERT", "UPDATE", "DELETE")) and "PUBLISH_AT <=" not in statement


@contextmanager
def _paused(moment):
    """İlk yazma ifadesini çalıştıran request'i `release` set edilene kadar bekletir."""
    reached, release = threading.Event(), threading.Event()
    lock = threading.Lock()

    def pause(conn, cursor, statement, parameters, context, executemany):
        if not _is_write(statement):
            return
        with lock:
            if reached.is_set():
                return
            reached.set()
        release.wait(15)

    engine = get_engine()
    event.listen(engine, moment, pause)
    try:
        yield reached, release
    finally:
        release.set()
        event.remove(engine, moment, pause)


def _interleave(moment, first_request, second_request):
    """İlk request yazarken beklerken ikincisini başlatır; iki response'u döner.

    İkinci request ilkinin kilidini bekleyebilir; bu yüzden ilk request en geç bir saniye sonra devam eder.
    """
    with ThreadPoolExecutor(max_workers=2) as pool:
        with _paused(moment) as (reached, release):
            first = pool.submit(first_request)
            while not reached.is_set() and not first.done():
                reached.wait(0.05)
            assert reached.is_set(), f"yazma ifadesi çalışmadı: {first.result().status_code}"
            second = pool.submit(second_request)
            wait([second], timeout=1)
            release.set()
            return first.result(timeout=30), second.result(timeout=30)


# `before`: yazma henüz yapılmamıştır. `after`: yazılmış ama commit edilmemiştir.
MOMENTS = pytest.mark.parametrize("moment", ["before_cursor_execute", "after_cursor_execute"], ids=["before", "after"])


@MOMENTS
def test_concurrent_renames_to_same_title_get_different_slugs(committed, record_property, moment):
    record_property("wi", "update-slug-on-title-change#1.4")
    client, headers, suffix = TestClient(app), committed["headers"], committed["suffix"]
    slugs = [_create(client, headers, f"{name} {suffix}")["slug"] for name in ("Bir", "İki")]

    def rename(slug):
        return lambda: _call("PUT", f"/api/articles/{slug}", headers=headers, json={"article": {"title": f"Ortak {suffix}"}})

    responses = _interleave(moment, rename(slugs[0]), rename(slugs[1]))

    assert [r.status_code for r in responses] == [200, 200]
    renamed = [r.json()["article"]["slug"] for r in responses]
    assert len(set(renamed)) == 2
    assert all(slug.startswith(f"ortak-{suffix}") for slug in renamed)
    assert [_read(client, slug)["slug"] for slug in slugs] == renamed


@MOMENTS
@pytest.mark.parametrize("first", ["create", "rename"])
def test_concurrent_create_and_rename_get_different_slugs(committed, record_property, moment, first):
    record_property("wi", "update-slug-on-title-change#1.4")
    client, headers, suffix = TestClient(app), committed["headers"], committed["suffix"]
    old = _create(client, headers, f"Bir {suffix}")["slug"]
    title = f"Ortak {suffix}"
    requests = {
        "create": lambda: _call(
            "POST", "/api/articles", headers=headers, json={"article": {"title": title, "description": "d", "body": "b"}}
        ),
        "rename": lambda: _call("PUT", f"/api/articles/{old}", headers=headers, json={"article": {"title": title}}),
    }
    second = "rename" if first == "create" else "create"

    responses = dict(zip((first, second), _interleave(moment, requests[first], requests[second])))

    assert (responses["create"].status_code, responses["rename"].status_code) == (201, 200)
    created = responses["create"].json()["article"]["slug"]
    renamed = responses["rename"].json()["article"]["slug"]
    assert created != renamed
    assert created.startswith(f"ortak-{suffix}") and renamed.startswith(f"ortak-{suffix}")
    assert _read(client, old)["slug"] == renamed


@MOMENTS
def test_concurrent_renames_of_same_article_stay_consistent(committed, record_property, moment):
    record_property("wi", "update-slug-on-title-change#1.4")
    client, headers, suffix = TestClient(app), committed["headers"], committed["suffix"]
    old = _create(client, headers, f"Ilk {suffix}")["slug"]
    expected = {f"Birinci {suffix}": f"birinci-{suffix}", f"Ikinci {suffix}": f"ikinci-{suffix}"}

    def rename(title):
        return lambda: _call("PUT", f"/api/articles/{old}", headers=headers, json={"article": {"title": title}})

    responses = _interleave(moment, *(rename(title) for title in expected))

    assert [r.status_code for r in responses] == [200, 200]
    current = _read(client, old)
    assert current["slug"] == expected[current["title"]]
    # İki istekte dönen adresler de aynı makaleyi açmaya devam eder.
    assert [_read(client, r.json()["article"]["slug"]) for r in responses] == [current, current]


# 1.5: yeni davranış uçtan uca


def test_draft_and_published_articles_get_new_slug_from_new_title(client, record_property):
    record_property("wi", "update-slug-on-title-change#1.5")
    headers = _register(client)

    for draft, name in [(False, "yayim"), (True, "taslak")]:
        old = _create(client, headers, f"{name} eski", draft=draft)["slug"]
        updated = _update(client, headers, old, title=f"{name} yeni")

        assert updated["slug"] == f"{name}-yeni"
        assert _read(client, old, headers) == updated
