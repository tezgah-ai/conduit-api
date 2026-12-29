"""`GET /api/sitemap.xml` ve `GET /api/robots.txt`: site haritası ve arama motoru bildirimi.

Testlerin beklediği adlar:

- `conduit.repositories.articles.find_for_sitemap(session, limit)`: yayımlanmış, silinmemiş makalelerin
  `(slug, updated_at)` satırları, yeni yayımlanan önce; en çok `limit` satır. Önce `publish_due` çalışır.
- `conduit.api.sitemap.URL_LIMIT`: site haritasındaki en çok adres sayısı (50 000); istek sırasında okunur.
"""
import re
import secrets
import xml.etree.ElementTree as ET
from datetime import UTC, datetime, timedelta, timezone
from urllib.parse import unquote

import pytest
from sqlalchemy import text, update

from conduit.models.article import Article

WEB_URL = "https://web.example.test"
NAMESPACE = "http://www.sitemaps.org/schemas/sitemap/0.9"
NS = {"s": NAMESPACE}
SITEMAP = "/api/sitemap.xml"
ROBOTS = "/api/robots.txt"
FUTURE = "2099-01-15T12:30:00Z"
# Zamanı gelmiş makalenin yayın zamanı.
DUE = datetime(2002, 1, 1, 12, 0, tzinfo=UTC)
BASE_TIME = datetime(2020, 3, 4, 5, 6, 7, tzinfo=UTC)


@pytest.fixture(autouse=True)
def _web_url(monkeypatch):
    # Sondaki `/` adreslerde `//` üretmemelidir.
    monkeypatch.setenv("WEB_URL", f"{WEB_URL}/")


def _register(client, username="yazar"):
    user = {"username": username, "email": f"u{secrets.token_hex(8)}@jake.jake", "password": "jakejake"}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _create(client, headers, title, **fields):
    article = {"title": title, "description": "d", "body": "b", "tagList": [], **fields}
    response = client.post("/api/articles", headers=headers, json={"article": article})
    assert response.status_code == 201
    return response.json()["article"]["slug"]


def _set(session, current_slug, /, **values):
    session.execute(update(Article).where(Article.slug == current_slug).values(**values))
    session.commit()


def _delete(client, headers, slug):
    assert client.delete(f"/api/articles/{slug}", headers=headers).status_code == 204


def _urls(client, headers=None):
    """200 dönen site haritasındaki `(loc, lastmod)` çiftleri."""
    response = client.get(SITEMAP, headers=headers)
    assert response.status_code == 200
    root = ET.fromstring(response.content)
    assert root.tag == f"{{{NAMESPACE}}}urlset"
    return [(url.findtext("s:loc", namespaces=NS), url.findtext("s:lastmod", namespaces=NS)) for url in root]


def _locs(client, headers=None):
    return sorted(loc for loc, _ in _urls(client, headers))


def _page(slug):
    return f"{WEB_URL}/article/{slug}"


def _pages(*slugs):
    return sorted(_page(slug) for slug in slugs)


def test_query_gives_published_articles_newest_published_first(client, session, record_property):
    record_property("wi", "add-sitemap#1.1")
    from conduit.repositories.articles import find_for_sitemap

    author, other = _register(client), _register(client, "baska")
    # Yayın zamanı sırası oluşturma ve güncellenme sırasından farklıdır.
    middle = _create(client, author, "Orta")
    newest = _create(client, other, "Yeni")
    oldest = _create(client, author, "Eski")
    _create(client, author, "Taslak", draft=True)
    deleted = _create(client, author, "Silinmiş")
    _delete(client, author, deleted)
    updated = {oldest: BASE_TIME + timedelta(days=30), middle: BASE_TIME + timedelta(days=20), newest: BASE_TIME + timedelta(days=10)}
    for day, slug in enumerate((oldest, middle, newest)):
        _set(session, slug, created_at=BASE_TIME + timedelta(days=day), updated_at=updated[slug])

    found = [(slug, updated_at) for slug, updated_at in find_for_sitemap(session, 10)]

    assert found == [(slug, updated[slug]) for slug in (newest, middle, oldest)]


def test_query_publishes_due_drafts_first(client, session, record_property):
    record_property("wi", "add-sitemap#1.1")
    from conduit.repositories.articles import find_for_sitemap

    author = _register(client)
    slug = _create(client, author, "Zamanı gelen", publishAt=FUTURE)
    _set(session, slug, publish_at=DUE)

    found = [(found_slug, updated_at) for found_slug, updated_at in find_for_sitemap(session, 10)]

    assert found == [(slug, DUE)]


def test_only_the_current_slug_is_listed(client, record_property):
    record_property("wi", "add-sitemap#1.1")
    author = _register(client)
    old_slug = _create(client, author, "Eski başlık")
    updated = client.put(f"/api/articles/{old_slug}", headers=author, json={"article": {"title": "Yeni başlık"}})
    assert updated.status_code == 200
    new_slug = updated.json()["article"]["slug"]

    assert new_slug != old_slug
    assert _locs(client) == [_page(new_slug)]


@pytest.mark.parametrize("authorization", [None, "Token bozuk", "Bearer x"], ids=["none", "bad-token", "bad-scheme"])
def test_sitemap_is_xml_and_does_not_require_or_read_authorization(client, record_property, authorization):
    record_property("wi", "add-sitemap#1.2")
    first = _create(client, _register(client), "Bir")
    second = _create(client, _register(client, "baska"), "İki")
    headers = None if authorization is None else {"Authorization": authorization}

    response = client.get(SITEMAP, headers=headers)

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/xml")
    assert _locs(client, headers) == _pages(first, second)


def test_slug_is_url_encoded_in_the_address(client, session, record_property):
    record_property("wi", "add-sitemap#1.2")
    author = _register(client)
    slug = _create(client, author, "A")
    raw = "gezi notları/bir?iki#üç%&<dört>"
    _set(session, slug, slug=raw)

    [(loc, _)] = _urls(client)

    prefix = f"{WEB_URL}/article/"
    assert loc.startswith(prefix)
    encoded = loc.removeprefix(prefix)
    # Ayırıcı, boşluk ve ASCII dışı karakter adreste ham haliyle kalmaz.
    assert re.fullmatch(r"(%[0-9A-Fa-f]{2}|[A-Za-z0-9\-._~!$&'()*+,;=:@])+", encoded)
    assert unquote(encoded) == raw


def test_sitemap_is_not_cut_at_the_article_list_page_size(client, record_property):
    record_property("wi", "add-sitemap#1.2")
    author = _register(client)
    slugs = [_create(client, author, f"Yazı {number}") for number in range(21)]

    assert _locs(client) == _pages(*slugs)


def test_sitemap_without_articles_is_an_empty_urlset(client, record_property):
    record_property("wi", "add-sitemap#1.3")

    assert _urls(client) == []


def test_sitemap_holds_only_the_newest_articles_up_to_the_limit(client, session, record_property, monkeypatch):
    record_property("wi", "add-sitemap#1.3")
    author = _register(client)
    # Yayın zamanı sırası oluşturma sırasından farklıdır.
    middle = _create(client, author, "Orta")
    newest = _create(client, author, "Yeni")
    oldest = _create(client, author, "Eski")
    for day, slug in enumerate((oldest, middle, newest)):
        _set(session, slug, created_at=BASE_TIME + timedelta(days=day))
    # Görünmeyen yazılar sınırdan yer kaplamaz.
    _create(client, author, "Taslak", draft=True)
    _delete(client, author, _create(client, author, "Silinmiş"))
    monkeypatch.setattr("conduit.api.sitemap.URL_LIMIT", 2)

    assert _locs(client) == _pages(newest, middle)


def test_sitemap_limit_is_fifty_thousand(record_property):
    record_property("wi", "add-sitemap#1.3")
    from conduit.api.sitemap import URL_LIMIT

    assert URL_LIMIT == 50_000


@pytest.mark.parametrize("authorization", [None, "Token bozuk", "Bearer x"], ids=["none", "bad-token", "bad-scheme"])
def test_robots_txt_points_to_the_sitemap_and_blocks_nothing(client, record_property, authorization):
    record_property("wi", "add-sitemap#1.4")
    headers = None if authorization is None else {"Authorization": authorization}

    response = client.get(ROBOTS, headers=headers)

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain")
    lines = [line.strip() for line in response.text.splitlines()]
    assert "User-agent: *" in lines
    assert f"Sitemap: {WEB_URL}/sitemap.xml" in lines
    assert [line for line in lines if line.startswith("Disallow")] == ["Disallow:"]


@pytest.mark.parametrize("with_token", [False, True], ids=["anonymous", "own-token"])
def test_draft_scheduled_and_deleted_articles_are_left_out(client, record_property, with_token):
    record_property("wi", "add-sitemap#1.5")
    author = _register(client)
    visible = _create(client, author, "Görünen")
    _create(client, author, "Taslak", draft=True)
    _create(client, author, "Zamanlanmış", publishAt=FUTURE)
    _delete(client, author, _create(client, author, "Silinmiş"))

    assert _locs(client, author if with_token else None) == [_page(visible)]


def test_due_article_is_listed_with_its_publish_date(client, session, record_property):
    record_property("wi", "add-sitemap#1.5")
    author = _register(client)
    slug = _create(client, author, "Zamanı gelen", publishAt=FUTURE)
    _set(session, slug, publish_at=DUE)

    assert _urls(client) == [(_page(slug), "2002-01-01")]


def test_restored_article_is_listed_again(client, record_property):
    record_property("wi", "add-sitemap#1.5")
    author = _register(client)
    slug = _create(client, author, "Geri alınan")
    _delete(client, author, slug)
    assert client.post(f"/api/user/deleted-articles/{slug}/restore", headers=author).status_code == 200

    assert _locs(client) == [_page(slug)]


@pytest.mark.parametrize(
    ("updated_at", "day"),
    [
        (datetime(2021, 3, 4, 23, 59, 59, 999999, tzinfo=UTC), "2021-03-04"),
        (datetime(2021, 3, 5, 0, 0, tzinfo=UTC), "2021-03-05"),
        (datetime(2021, 3, 5, 1, 0, tzinfo=timezone(timedelta(hours=3))), "2021-03-04"),
    ],
    ids=["end-of-day", "start-of-day", "other-offset"],
)
@pytest.mark.parametrize("database_zone", ["Asia/Tokyo", "America/New_York"])
def test_lastmod_is_the_utc_date_of_the_last_update(
    client, connection, session, record_property, database_zone, updated_at, day
):
    record_property("wi", "add-sitemap#1.5")
    # Veritabanı oturumunun saat dilimi sonucu değiştirmemelidir.
    connection.execute(text(f"SET LOCAL TIME ZONE '{database_zone}'"))
    author = _register(client)
    slug = _create(client, author, "A")
    _set(session, slug, created_at=BASE_TIME, updated_at=updated_at)

    assert _urls(client) == [(_page(slug), day)]
