"""Profil yıl arşivi: `GET /api/profiles/:username/article-years` ve makale listesinin `year` parametresi."""
from datetime import datetime, timezone

import pytest
from sqlalchemy import delete, update

from conduit.models.article import Article

FUTURE = "2099-01-15T12:30:00Z"


@pytest.fixture(autouse=True)
def no_articles(session):
    """Veritabanında önceden kalan makaleleri testin transaction'ı içinde kaldırır."""
    session.execute(delete(Article))
    session.commit()


def _utc(*parts):
    return datetime(*parts, tzinfo=timezone.utc)


def _register(client, username="jake", email="jake@jake.jake"):
    """Kullanıcıyı kaydeder ve `Authorization` header'ını döner."""
    user = {"username": username, "email": email, "password": "jakejake"}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _set_values(session, slug, **values):
    session.execute(update(Article).where(Article.slug == slug).values(**values))
    session.commit()


def _create(client, session, headers, title, created_at, **fields):
    """Makaleyi oluşturur, `createdAt` değerini `created_at` yapar ve `slug`'ı döner."""
    article = {"title": title, "description": "Açıklama", "body": "Gövde", **fields}
    response = client.post("/api/articles", headers=headers, json={"article": article})
    assert response.status_code == 201
    slug = response.json()["article"]["slug"]
    _set_values(session, slug, created_at=created_at)
    return slug


def _years(client, username="jake", headers=None):
    response = client.get(f"/api/profiles/{username}/article-years", headers=headers or {})
    assert response.status_code == 200
    return response.json()


def _list(client, **params):
    response = client.get("/api/articles", params=params)
    assert response.status_code == 200
    return response.json()


def _titles(body):
    return [article["title"] for article in body["articles"]]


# 1.1: yıl adresi


def test_article_years_counts_each_year_newest_first_for_that_author_only(client, session, record_property):
    record_property("wi", "add-profile-year-archive#1.1")
    jake = _register(client)
    other = _register(client, "other", "other@jake.jake")
    # Oluşturulma sırası yıl sırasından farklıdır.
    _create(client, session, jake, "B1", _utc(2023, 3, 1))
    _create(client, session, jake, "C1", _utc(2025, 3, 1))
    _create(client, session, jake, "A1", _utc(2021, 3, 1))
    _create(client, session, jake, "C2", _utc(2025, 7, 1))
    _create(client, session, jake, "C3", _utc(2025, 9, 1))
    _create(client, session, jake, "B2", _utc(2023, 7, 1))
    _create(client, session, other, "Other", _utc(2024, 3, 1))

    assert _years(client) == {
        "years": [{"year": 2025, "count": 3}, {"year": 2023, "count": 2}, {"year": 2021, "count": 1}]
    }


def test_article_years_does_not_count_drafts_scheduled_or_deleted_articles(client, session, record_property):
    record_property("wi", "add-profile-year-archive#1.1")
    jake = _register(client)
    _create(client, session, jake, "Published", _utc(2025, 3, 1))
    _create(client, session, jake, "Draft", _utc(2024, 3, 1), draft=True)
    _create(client, session, jake, "Scheduled", _utc(2023, 3, 1), publishAt=FUTURE)
    deleted = _create(client, session, jake, "Deleted", _utc(2022, 3, 1))
    assert client.delete(f"/api/articles/{deleted}", headers=jake).status_code == 204

    expected = {"years": [{"year": 2025, "count": 1}]}
    assert _years(client, headers=jake) == expected
    assert _years(client) == expected


def test_article_years_is_empty_for_a_user_without_published_articles(client, session, record_property):
    record_property("wi", "add-profile-year-archive#1.1")
    jake = _register(client)
    _create(client, session, jake, "Draft", _utc(2025, 3, 1), draft=True)

    assert _years(client) == {"years": []}


def test_article_years_of_unknown_user_is_the_profile_404(client, record_property):
    record_property("wi", "add-profile-year-archive#1.1")

    response = client.get("/api/profiles/nobody/article-years")

    assert response.status_code == 404
    assert response.json() == {"errors": {"profile": ["not found"]}}


def test_article_years_finds_a_username_containing_a_slash(client, session, record_property):
    record_property("wi", "add-profile-year-archive#1.1")
    author = _register(client, "jake/doe", "doe@jake.jake")
    _create(client, session, author, "Slash", _utc(2025, 3, 1))

    assert _years(client, "jake/doe") == {"years": [{"year": 2025, "count": 1}]}


# 1.2: yıl Türkiye saatine (UTC+3) göredir; sayım ve süzgeç aynı sınırları kullanır


def test_year_boundary_is_new_year_in_utc_plus_3_for_counts_and_filter(client, session, record_property):
    record_property("wi", "add-profile-year-archive#1.2")
    jake = _register(client)
    _create(client, session, jake, "Start of 2024", _utc(2023, 12, 31, 21, 0, 0))
    _create(client, session, jake, "End of 2024", _utc(2024, 12, 31, 20, 59, 59, 999999))
    _create(client, session, jake, "Start of 2025", _utc(2024, 12, 31, 21, 0, 0))
    _create(client, session, jake, "End of 2025", _utc(2025, 12, 31, 20, 59, 59, 999999))
    _create(client, session, jake, "Start of 2026", _utc(2025, 12, 31, 21, 0, 0))

    assert _years(client) == {
        "years": [{"year": 2026, "count": 1}, {"year": 2025, "count": 2}, {"year": 2024, "count": 2}]
    }
    for year, titles in [
        ("2024", ["End of 2024", "Start of 2024"]),
        ("2025", ["End of 2025", "Start of 2025"]),
        ("2026", ["Start of 2026"]),
    ]:
        body = _list(client, author="jake", year=year)
        assert _titles(body) == titles
        assert body["articlesCount"] == len(titles)


# 1.3: `GET /api/articles` isteğinin `year` parametresi


def test_year_filter_applies_to_pagination_and_count(client, session, record_property):
    record_property("wi", "add-profile-year-archive#1.3")
    jake = _register(client)
    other = _register(client, "other", "other@jake.jake")
    _create(client, session, jake, "Old", _utc(2023, 3, 1))
    _create(client, session, jake, "First", _utc(2024, 3, 1))
    _create(client, session, jake, "Second", _utc(2024, 4, 1))
    _create(client, session, jake, "New", _utc(2025, 3, 1))
    _create(client, session, other, "Other", _utc(2024, 3, 1))

    body = _list(client, author="jake", year="2024", limit=1, offset=1)

    assert _titles(body) == ["First"]
    assert body["articlesCount"] == 2


@pytest.mark.parametrize("year", ["1900", "2999"])
def test_year_at_the_ends_of_the_accepted_range_filters(client, session, record_property, year):
    record_property("wi", "add-profile-year-archive#1.3")
    jake = _register(client)
    _create(client, session, jake, "A", _utc(2025, 3, 1))

    assert _list(client, author="jake", year=year) == {"articles": [], "articlesCount": 0}


@pytest.mark.parametrize(
    "year",
    [
        "abc",
        "",
        "26",
        "1899",
        "3000",
        "9999",
        "02025",
        "+2025",
        " 2025",
        "2025\n",
        "2025.0",
        "٢٠٢٥",
        "２０２５",
        "\x00",
    ],
    ids=[
        "word",
        "empty",
        "two-digits",
        "below-range",
        "above-range",
        "far-above-range",
        "five-digits",
        "sign",
        "leading-space",
        "trailing-newline",
        "decimal",
        "arabic-indic-digits",
        "fullwidth-digits",
        "nul",
    ],
)
def test_invalid_year_is_ignored(client, session, record_property, year):
    record_property("wi", "add-profile-year-archive#1.3")
    jake = _register(client)
    _create(client, session, jake, "Old", _utc(2023, 3, 1))
    _create(client, session, jake, "New", _utc(2025, 3, 1))

    body = _list(client, author="jake", year=year)

    assert _titles(body) == ["New", "Old"]
    assert body["articlesCount"] == 2


@pytest.mark.parametrize("params", [{}, {"tag": "dragons"}, {"favorited": "fan"}], ids=["alone", "tag", "favorited"])
def test_year_without_author_is_ignored(client, session, record_property, params):
    record_property("wi", "add-profile-year-archive#1.3")
    jake = _register(client)
    fan = _register(client, "fan", "fan@jake.jake")
    slug = _create(client, session, jake, "A", _utc(2025, 3, 1), tagList=["dragons"])
    assert client.post(f"/api/articles/{slug}/favorite", headers=fan).status_code == 200

    body = _list(client, year="1999", **params)

    assert _titles(body) == ["A"]
    assert body["articlesCount"] == 1


# 1.4: süresi gelen zamanlanmış yazı ve sabit yazı


@pytest.mark.parametrize("first_read", ["years", "list"])
def test_due_scheduled_article_is_published_before_counting_and_filtering(client, session, record_property, first_read):
    record_property("wi", "add-profile-year-archive#1.4")
    jake = _register(client)
    slug = _create(client, session, jake, "Due", _utc(1999, 1, 1), publishAt=FUTURE)
    # Test gerçek zamanı beklemez: yayın zamanı geçmişe alınır. UTC'de 2002, Türkiye saatinde 2003'tür.
    _set_values(session, slug, publish_at=_utc(2002, 12, 31, 21, 30))

    # Zamanı gelen yazıyı ilk isteğin kendisi yayımlamalıdır.
    if first_read == "years":
        assert _years(client) == {"years": [{"year": 2003, "count": 1}]}
    else:
        body = _list(client, author="jake", year="2003")
        assert _titles(body) == ["Due"]
        assert body["articlesCount"] == 1


def test_pinned_first_does_not_list_a_pinned_article_of_another_year(client, session, record_property):
    record_property("wi", "add-profile-year-archive#1.4")
    jake = _register(client)
    pinned = _create(client, session, jake, "Pinned", _utc(2023, 3, 1))
    _create(client, session, jake, "First", _utc(2025, 3, 1))
    _create(client, session, jake, "Second", _utc(2025, 4, 1))
    assert client.post(f"/api/articles/{pinned}/pin", headers=jake).status_code == 200

    body = _list(client, author="jake", year="2025", pinnedFirst="true")

    assert _titles(body) == ["Second", "First"]
    assert body["articlesCount"] == 2
