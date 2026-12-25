"""Makale modeli ve migration'ı: veritabanının `alembic upgrade head` ile hazırlandığı varsayılır."""
from datetime import datetime

import pytest
from sqlalchemy.exc import IntegrityError


def _author(session, username="article-author"):
    from conduit.models.user import User

    user = User(username=username, email=f"{username}@jake.jake", password_hash="x")
    session.add(user)
    session.commit()
    return user


def _article(**values):
    from conduit.models.article import Article

    fields = {"slug": "model-article", "title": "Başlık", "description": "Açıklama", "body": "Gövde", "tag_list": []}
    return Article(**{**fields, **values})


@pytest.mark.parametrize("tags", [["training", "dragons", "a"], []], ids=["ordered", "empty"])
def test_article_is_persisted_with_author_tags_and_timestamps(session, record_property, tags):
    record_property("wi", "add-articles#1.1")
    from conduit.models.article import Article

    author = _author(session)
    article = _article(author=author, tag_list=tags)
    session.add(article)
    session.commit()
    article_id = article.id
    session.expunge_all()

    stored = session.get(Article, article_id)
    assert (stored.slug, stored.title, stored.description, stored.body) == (
        "model-article",
        "Başlık",
        "Açıklama",
        "Gövde",
    )
    assert list(stored.tag_list) == tags
    assert stored.author.username == "article-author"
    assert isinstance(stored.created_at, datetime)
    assert isinstance(stored.updated_at, datetime)


def test_database_rejects_duplicate_slug(session, record_property):
    record_property("wi", "add-articles#1.1")
    author = _author(session)
    session.add(_article(author=author))
    session.commit()

    session.add(_article(author=author, title="Başka başlık"))
    with pytest.raises(IntegrityError):
        session.commit()


def test_database_rejects_article_without_author(session, record_property):
    record_property("wi", "add-articles#1.1")
    session.add(_article())

    with pytest.raises(IntegrityError):
        session.commit()
