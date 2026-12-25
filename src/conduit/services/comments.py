from typing import Any

from sqlalchemy.orm import Session

from conduit.core.errors import ApiError
from conduit.models.article import Article
from conduit.models.comment import Comment
from conduit.models.user import User
from conduit.repositories import comments
from conduit.services.validation import validate_comment_create

# `comments.id` kolonunun (PostgreSQL integer) alabileceği en büyük değer.
MAX_ID = 2**31 - 1


def _parse_id(value: str) -> int | None:
    """Yorum id'si olabilecek sayı; sayı olmayan ya da aralık dışı değer için `None`."""
    # Çok uzun string `int()` sınırını aşar; önce uzunluğa bakılır.
    if not (value.isascii() and value.isdigit()) or len(value) > len(str(MAX_ID)):
        return None
    number = int(value)
    return number if number <= MAX_ID else None


def create(session: Session, article: Article, author: User, body: Any) -> Comment:
    fields = validate_comment_create(body)
    comment = Comment(body=fields["body"], article=article, author=author)
    comments.add(session, comment)
    return comment


def list_for(session: Session, article: Article) -> list[Comment]:
    return comments.find_by_article(session, article.id)


def delete(session: Session, article: Article, user: User, comment_id: str) -> None:
    """Sıra: yorum bu makalede yoksa 404, sahibi başkasıysa 403."""
    number = _parse_id(comment_id)
    comment = None if number is None else comments.get(session, number)
    if comment is None or comment.article_id != article.id:
        raise ApiError(404, {"comment": ["not found"]})
    if comment.author_id != user.id:
        raise ApiError(403, {"comment": ["forbidden"]})
    comments.delete(session, comment)
