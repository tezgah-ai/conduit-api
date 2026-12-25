"""Favori service'i: `favorite`, `unfavorite`, `counts` ve `favorited_ids`."""


def _user(session, username):
    from conduit.models.user import User

    user = User(username=username, email=f"{username}@jake.jake", password_hash="x")
    session.add(user)
    session.commit()
    return user


def _article(session, author, slug):
    from conduit.models.article import Article

    article = Article(slug=slug, title=slug, description="d", body="b", tag_list=[], author_id=author.id)
    session.add(article)
    session.commit()
    return article


def test_counts_and_favorited_ids_cover_many_articles(session, record_property):
    record_property("wi", "add-favorites#1.2")
    from conduit.services import favorites

    jake, anna = _user(session, "fav-jake"), _user(session, "fav-anna")
    first, second, third = (_article(session, jake, slug) for slug in ("fav-1", "fav-2", "fav-3"))
    ids = [first.id, second.id, third.id]

    favorites.favorite(session, jake, first)
    favorites.favorite(session, anna, first)
    favorites.favorite(session, anna, second)

    counts = favorites.counts(session, ids)
    assert [counts.get(article_id, 0) for article_id in ids] == [2, 1, 0]
    assert favorites.favorited_ids(session, jake, ids) == {first.id}
    assert favorites.favorited_ids(session, anna, ids) == {first.id, second.id}
    # Yalnızca sorulan makaleler döner.
    assert favorites.favorited_ids(session, anna, [second.id, third.id]) == {second.id}
    assert favorites.favorited_ids(session, None, ids) == set()


def test_repeated_favorite_is_counted_once(session, record_property):
    record_property("wi", "add-favorites#1.2")
    from conduit.services import favorites

    jake = _user(session, "fav-jake")
    article = _article(session, jake, "fav-1")

    favorites.favorite(session, jake, article)
    favorites.favorite(session, jake, article)

    assert favorites.counts(session, [article.id]).get(article.id, 0) == 1
    assert favorites.favorited_ids(session, jake, [article.id]) == {article.id}


def test_repeated_unfavorite_removes_only_that_favorite(session, record_property):
    record_property("wi", "add-favorites#1.2")
    from conduit.services import favorites

    jake, anna = _user(session, "fav-jake"), _user(session, "fav-anna")
    first, second = _article(session, jake, "fav-1"), _article(session, jake, "fav-2")
    favorites.favorite(session, jake, first)
    favorites.favorite(session, jake, second)
    favorites.favorite(session, anna, first)

    favorites.unfavorite(session, jake, first)
    favorites.unfavorite(session, jake, first)

    counts = favorites.counts(session, [first.id, second.id])
    assert [counts.get(first.id, 0), counts.get(second.id, 0)] == [1, 1]
    assert favorites.favorited_ids(session, jake, [first.id, second.id]) == {second.id}
    assert favorites.favorited_ids(session, anna, [first.id, second.id]) == {first.id}
