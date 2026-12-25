"""Favori modeli ve migration'ı: veritabanının `alembic upgrade head` ile hazırlandığı varsayılır."""
import pytest
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError


def _user_id(session, username):
    from conduit.models.user import User

    user = User(username=username, email=f"{username}@jake.jake", password_hash="x")
    session.add(user)
    session.commit()
    return user.id


def _article_id(session, author_id, slug):
    from conduit.models.article import Article

    article = Article(slug=slug, title=slug, description="d", body="b", tag_list=[], author_id=author_id)
    session.add(article)
    session.commit()
    return article.id


def _pairs(session, user_ids):
    from conduit.models.favorite import Favorite

    query = select(Favorite).where(Favorite.user_id.in_(user_ids))
    return sorted((favorite.user_id, favorite.article_id) for favorite in session.scalars(query))


def test_favorite_is_persisted_per_user_and_article(session, record_property):
    record_property("wi", "add-favorites#1.1")
    from conduit.models.favorite import Favorite

    jake, anna = _user_id(session, "fav-jake"), _user_id(session, "fav-anna")
    first, second = _article_id(session, jake, "fav-first"), _article_id(session, jake, "fav-second")
    pairs = [(jake, first), (anna, first), (anna, second)]
    session.add_all([Favorite(user_id=user_id, article_id=article_id) for user_id, article_id in pairs])
    session.commit()
    session.expunge_all()

    assert _pairs(session, [jake, anna]) == sorted(pairs)


def test_database_rejects_duplicate_favorite(session, record_property):
    record_property("wi", "add-favorites#1.1")
    from conduit.models.favorite import Favorite

    jake = _user_id(session, "fav-jake")
    article_id = _article_id(session, jake, "fav-first")
    session.add(Favorite(user_id=jake, article_id=article_id))
    session.commit()
    session.expunge_all()
    session.add(Favorite(user_id=jake, article_id=article_id))

    with pytest.raises(IntegrityError):
        session.commit()


def test_database_deletes_favorites_with_their_article(session, record_property):
    record_property("wi", "add-favorites#1.1")
    from conduit.models.article import Article
    from conduit.models.favorite import Favorite

    jake = _user_id(session, "fav-jake")
    deleted, kept = _article_id(session, jake, "fav-deleted"), _article_id(session, jake, "fav-kept")
    session.add_all([Favorite(user_id=jake, article_id=deleted), Favorite(user_id=jake, article_id=kept)])
    session.commit()
    session.expunge_all()

    session.execute(delete(Article).where(Article.id == deleted))
    session.commit()

    assert _pairs(session, [jake]) == [(jake, kept)]
