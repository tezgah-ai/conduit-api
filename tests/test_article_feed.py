"""Kişisel akış sorgusu: `conduit.services.articles.feed(session, user, limit, offset)`.

`limit` ve `offset`, `articles.search` gibi istekteki metin halleriyle (ya da `None`) verilir;
dönen değer `(makaleler, toplam)` olur.
"""
from datetime import datetime, timedelta, timezone

import pytest


def _user(session, username):
    from conduit.models.user import User

    user = User(username=username, email=f"{username}@jake.jake", password_hash="x")
    session.add(user)
    session.commit()
    return user


def _follow(session, follower, followed):
    from conduit.models.follow import Follow

    session.add(Follow(follower_id=follower.id, followed_id=followed.id))
    session.commit()


def _article(session, author, title, minute):
    """`minute` büyüdükçe makale yenileşir."""
    from conduit.models.article import Article

    created_at = datetime(2020, 1, 1, tzinfo=timezone.utc) + timedelta(minutes=minute)
    article = Article(
        slug=f"feed-unit-{title}",
        title=title,
        description="d",
        body="b",
        tag_list=[],
        author_id=author.id,
        created_at=created_at,
        updated_at=created_at,
    )
    session.add(article)
    session.commit()
    return article


def _titles(found):
    return [article.title for article in found]


def test_feed_returns_only_followed_authors_newest_first(session, record_property):
    record_property("wi", "add-personal-feed#1.1")
    from conduit.services.articles import feed

    reader = _user(session, "feed-reader")
    x, y, z = (_user(session, username) for username in ("feed-x", "feed-y", "feed-z"))
    _follow(session, reader, x)
    _follow(session, reader, y)
    # Takip tek yönlüdür: `z`nin okuyucuyu takip etmesi akışı değiştirmez.
    _follow(session, z, reader)
    # Ekleme sırası `createdAt` sırasından farklıdır.
    _article(session, x, "A", 1)
    _article(session, x, "C", 3)
    _article(session, y, "B", 2)
    _article(session, z, "D", 4)
    _article(session, reader, "E", 5)

    found, total = feed(session, reader, None, None)

    assert _titles(found) == ["C", "B", "A"]
    assert total == 3


def test_feed_of_user_following_nobody_is_empty(session, record_property):
    record_property("wi", "add-personal-feed#1.1")
    from conduit.services.articles import feed

    reader, author = _user(session, "feed-reader"), _user(session, "feed-x")
    _article(session, author, "A", 1)
    _article(session, reader, "B", 2)

    found, total = feed(session, reader, None, None)

    assert list(found) == []
    assert total == 0


def test_feed_returns_twenty_newest_by_default(session, record_property):
    record_property("wi", "add-personal-feed#1.1")
    from conduit.services.articles import feed

    reader, author = _user(session, "feed-reader"), _user(session, "feed-x")
    _follow(session, reader, author)
    titles = [f"Makale {number}" for number in range(21)]
    for minute, title in enumerate(titles):
        _article(session, author, title, minute)

    found, total = feed(session, reader, None, None)

    assert _titles(found) == titles[:0:-1]
    assert total == 21


@pytest.mark.parametrize(
    ("limit", "offset", "titles"),
    [
        ("1", None, ["C"]),
        (None, "1", ["B", "A"]),
        ("1", "1", ["B"]),
        ("0", None, []),
        (None, "3", []),
    ],
    ids=["limit", "offset", "limit-and-offset", "zero-limit", "offset-past-end"],
)
def test_feed_paginates_and_counts_all_followed_articles(session, record_property, limit, offset, titles):
    record_property("wi", "add-personal-feed#1.1")
    from conduit.services.articles import feed

    reader, author, other = (_user(session, username) for username in ("feed-reader", "feed-x", "feed-z"))
    _follow(session, reader, author)
    for minute, title in enumerate(["A", "B", "C"]):
        _article(session, author, title, minute)
    _article(session, other, "D", 10)

    found, total = feed(session, reader, limit, offset)

    assert _titles(found) == titles
    assert total == 3
