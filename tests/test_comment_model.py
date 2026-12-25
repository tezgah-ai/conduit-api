"""Yorum modeli ve migration'ı: veritabanının `alembic upgrade head` ile hazırlandığı varsayılır."""
from datetime import datetime

import pytest
from sqlalchemy.exc import IntegrityError


def _user(session, username):
    from conduit.models.user import User

    user = User(username=username, email=f"{username}@jake.jake", password_hash="x")
    session.add(user)
    session.commit()
    return user


def _article(session, author, slug="comment-model-article"):
    from conduit.models.article import Article

    article = Article(slug=slug, title="Başlık", description="Açıklama", body="Gövde", tag_list=[], author=author)
    session.add(article)
    session.commit()
    return article


def test_comment_is_persisted_with_article_author_and_timestamps(session, record_property):
    record_property("wi", "add-comments#1.1")
    from conduit.models.comment import Comment

    article = _article(session, _user(session, "comment-article-author"))
    comment = Comment(body="Yorum metni", article=article, author=_user(session, "commenter"))
    session.add(comment)
    session.commit()
    comment_id = comment.id
    session.expunge_all()

    stored = session.get(Comment, comment_id)
    assert stored.body == "Yorum metni"
    assert stored.article.slug == "comment-model-article"
    assert stored.author.username == "commenter"
    assert isinstance(stored.created_at, datetime)
    assert isinstance(stored.updated_at, datetime)


@pytest.mark.parametrize("missing", ["article", "author"])
def test_database_rejects_comment_without_relation(session, record_property, missing):
    record_property("wi", "add-comments#1.1")
    from conduit.models.comment import Comment

    author = _user(session, "commenter")
    relations = {"article": _article(session, author), "author": author}
    del relations[missing]
    session.add(Comment(body="Yorum metni", **relations))

    with pytest.raises(IntegrityError):
        session.commit()


def test_deleting_article_deletes_only_its_comments(session, record_property):
    record_property("wi", "add-comments#1.1")
    from conduit.models.article import Article
    from conduit.models.comment import Comment

    author = _user(session, "comment-article-author")
    article = _article(session, author)
    other = _article(session, author, slug="other-article")
    comment = Comment(body="silinecek", article=article, author=_user(session, "commenter"))
    kept = Comment(body="kalacak", article=other, author=author)
    session.add_all([comment, kept])
    session.commit()
    article_id, comment_id, kept_id = article.id, comment.id, kept.id
    session.expunge_all()

    session.delete(session.get(Article, article_id))
    session.commit()
    session.expunge_all()

    assert session.get(Comment, comment_id) is None
    assert session.get(Comment, kept_id).body == "kalacak"
