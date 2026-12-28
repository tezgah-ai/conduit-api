"""Başlık eski bir başlığa dönünce makalenin kendi eski `slug`'ının yeniden kullanılması."""
import re

import pytest
from sqlalchemy import insert, select

from conduit.models.article import ArticleSlug


def _register(client, username="jake"):
    user = {"username": username, "email": f"{username}@jake.jake", "password": "jakejake"}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _create(client, headers, title):
    article = {"title": title, "description": "d", "body": "b"}
    response = client.post("/api/articles", headers=headers, json={"article": article})
    assert response.status_code == 201
    return response.json()["article"]["slug"]


def _rename(client, headers, slug, title):
    response = client.put(f"/api/articles/{slug}", headers=headers, json={"article": {"title": title}})
    assert response.status_code == 200
    return response.json()["article"]["slug"]


def _read(client, slug):
    response = client.get(f"/api/articles/{slug}")
    assert response.status_code == 200
    return response.json()["article"]


def _add_old_slug(connection, current, old):
    """`current` adresli makaleye, bu işten önce birikmiş veri gibi, bir eski adres ekler."""
    article_id = connection.execute(select(ArticleSlug.article_id).where(ArticleSlug.slug == current)).scalar_one()
    connection.execute(insert(ArticleSlug).values(slug=old, article_id=article_id))


def _suffixed(client, headers, title):
    """Aynı başlıklı iki makale oluşturur; ikincisinin `slug`'ı ek almıştır. İkisinin `slug`'ını döner."""
    plain, suffixed = _create(client, headers, title), _create(client, headers, title)
    assert suffixed != plain
    return plain, suffixed


# 1.1: seçim sırası


@pytest.mark.parametrize(
    ("title", "back_title"),
    [
        ("Ortak ad", "Ortak ad"),
        ("Ortak ad", "  ORTAK AD!  "),
        ("u" * 100 + " ilk", "u" * 100 + " son"),
    ],
    ids=["same-title", "same-text", "truncated-to-limit"],
)
def test_suffixed_slug_comes_back_with_its_title(client, record_property, title, back_title):
    record_property("wi", "reuse-own-old-slug#1.1")
    headers = _register(client)
    plain, first = _suffixed(client, headers, title)
    second = _rename(client, headers, first, "Ara başlık")

    back = _rename(client, headers, second, back_title)

    assert back == first
    assert _read(client, second)["slug"] == first
    assert _read(client, plain)["slug"] == plain
    # Adres gidip gelmeye devam eder.
    assert _rename(client, headers, back, "Ara başlık") == second
    assert _rename(client, headers, second, title) == first


@pytest.mark.parametrize("title", ["Feed", "Drafts"])
def test_suffixed_slug_of_reserved_title_comes_back(client, record_property, title):
    record_property("wi", "reuse-own-old-slug#1.1")
    headers = _register(client)
    first = _create(client, headers, title)
    second = _rename(client, headers, first, "Ara başlık")

    assert _rename(client, headers, second, title) == first
    assert _read(client, second)["slug"] == first


def test_own_suffixed_slug_wins_over_freed_plain_slug(client, record_property):
    record_property("wi", "reuse-own-old-slug#1.1")
    headers = _register(client)
    plain, first = _suffixed(client, headers, "Boşalan ad")
    second = _rename(client, headers, first, "Ara başlık")
    assert client.delete(f"/api/articles/{plain}", headers=headers).status_code == 204
    assert client.delete(f"/api/user/deleted-articles/{plain}", headers=headers).status_code == 204

    assert _rename(client, headers, second, "Boşalan ad") == first


def test_own_plain_slug_wins_over_own_suffixed_slug(client, connection, record_property):
    record_property("wi", "reuse-own-old-slug#1.1")
    headers = _register(client)
    plain = _create(client, headers, "Eksiz ad")
    current = _rename(client, headers, plain, "Ara başlık")
    _add_old_slug(connection, current, "eksiz-ad-00000000")

    assert _rename(client, headers, current, "Eksiz ad") == plain


def test_current_slug_is_not_a_candidate(client, record_property):
    record_property("wi", "reuse-own-old-slug#1.1")
    headers = _register(client)
    current = _create(client, headers, "Kod deadbeef")

    assert _rename(client, headers, current, "Kod") == "kod"
    assert _read(client, current)["slug"] == "kod"


# 1.2: birden fazla ekli eski adres


@pytest.mark.parametrize("plain_taken", [True, False], ids=["plain-taken", "plain-free"])
def test_alphabetically_first_own_suffixed_slug_is_chosen(client, connection, record_property, plain_taken):
    record_property("wi", "reuse-own-old-slug#1.2")
    headers = _register(client)
    if plain_taken:
        _create(client, headers, "Çoklu ad")
    current = _create(client, headers, "Ara başlık")
    for suffix in ("ffffffff", "1a000000", "c0000000"):
        _add_old_slug(connection, current, f"coklu-ad-{suffix}")

    assert _rename(client, headers, current, "Çoklu ad") == "coklu-ad-1a000000"


# 1.3: seçilmeyen adresler ve sürüme dönme


def test_another_articles_suffixed_slug_is_not_chosen(client, connection, record_property):
    record_property("wi", "reuse-own-old-slug#1.3")
    headers = _register(client)
    _create(client, headers, "Paylaşılan ad")
    other = _create(client, headers, "Öteki makale")
    _add_old_slug(connection, other, "paylasilan-ad-00000000")
    current = _create(client, headers, "Ara başlık")
    _add_old_slug(connection, current, "paylasilan-ad-bbbbbbbb")

    assert _rename(client, headers, current, "Paylaşılan ad") == "paylasilan-ad-bbbbbbbb"
    assert _read(client, "paylasilan-ad-00000000")["slug"] == other


@pytest.mark.parametrize(
    "lookalike",
    ["Önek devam", "Önek abcdefgh", "Önek abc1234", "Önek abcdef123", "Önek deadbeef son"],
    ids=["word", "not-hex", "seven-hex", "nine-hex", "hex-then-more"],
)
def test_own_slug_only_sharing_the_prefix_is_not_chosen(client, record_property, lookalike):
    record_property("wi", "reuse-own-old-slug#1.3")
    headers = _register(client)
    plain = _create(client, headers, "Önek")
    old = _create(client, headers, lookalike)
    current = _rename(client, headers, old, "Ara başlık")

    renamed = _rename(client, headers, current, "Önek")

    assert renamed not in (plain, old, current)
    assert re.fullmatch(r"onek-[0-9a-f]{8}", renamed)
    assert _read(client, old)["slug"] == renamed


@pytest.mark.parametrize("title", ["Sürümlü ad", "Feed"])
def test_restoring_version_brings_back_suffixed_slug(client, record_property, title):
    record_property("wi", "reuse-own-old-slug#1.3")
    headers = _register(client)
    _create(client, headers, title)
    first = _create(client, headers, title)
    second = _rename(client, headers, first, "Ara başlık")
    listed = client.get(f"/api/articles/{second}/versions", headers=headers)
    assert listed.status_code == 200
    [version] = listed.json()["versions"]

    response = client.post(f"/api/articles/{second}/versions/{version['id']}/restore", headers=headers)

    assert response.status_code == 200
    assert response.json()["article"]["slug"] == first
    assert _read(client, second)["slug"] == first
