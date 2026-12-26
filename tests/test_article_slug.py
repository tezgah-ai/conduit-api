"""Slug üretimi: `conduit.services.articles.create` ve `update` üzerinden."""
import re

import pytest

SLUG = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")


def _author(session):
    from conduit.models.user import User

    user = User(username="slug-author", email="slug-author@jake.jake", password_hash="x")
    session.add(user)
    session.commit()
    return user


def _create(session, author, title):
    from conduit.services.articles import create

    return create(session, author, {"article": {"title": title, "description": "d", "body": "b"}})


def test_slug_is_derived_from_title(session, record_property):
    record_property("wi", "add-articles#1.2")
    article = _create(session, _author(session), "How to Train your Dragon?")

    assert SLUG.fullmatch(article.slug)
    assert article.slug.startswith("how-to-train-your-dragon")


@pytest.mark.parametrize(
    "title",
    ["!!!", "   ", "Çığ & Şöğüt", "Привет мир", "--a--  b--", "🐉"],
    ids=["punctuation", "spaces", "turkish", "cyrillic", "dashes", "emoji"],
)
def test_slug_is_url_safe_and_not_empty(session, record_property, title):
    record_property("wi", "add-articles#1.2")
    article = _create(session, _author(session), title)

    assert SLUG.fullmatch(article.slug)


@pytest.mark.parametrize("title", ["Feed", "feed", "  FEED!  "])
def test_slug_is_never_feed(session, record_property, title):
    record_property("wi", "add-articles#1.2")
    author = _author(session)

    slugs = [_create(session, author, title).slug for _ in range(2)]

    assert all(SLUG.fullmatch(slug) for slug in slugs)
    assert "feed" not in slugs
    assert len(set(slugs)) == 2


@pytest.mark.parametrize(
    "titles",
    [["Dragons", "Dragons", "Dragons", "Dragons 2"], ["!!!", "!!!", "???"]],
    ids=["same-title", "unreadable-title"],
)
def test_slugs_are_unique(session, record_property, titles):
    record_property("wi", "add-articles#1.2")
    author = _author(session)

    slugs = [_create(session, author, title).slug for title in titles]

    assert all(SLUG.fullmatch(slug) for slug in slugs)
    assert len(set(slugs)) == len(titles)


def test_slug_follows_title_on_update_and_ignores_sent_slug(session, record_property):
    record_property("wi", "update-slug-on-title-change#1.5")
    from conduit.services.articles import update

    article = _create(session, _author(session), "Old title")

    updated = update(session, article, {"article": {"title": "New title", "slug": "another-slug"}})

    assert updated.title == "New title"
    assert updated.slug == "new-title"
