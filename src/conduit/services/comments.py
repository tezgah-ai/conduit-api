from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from conduit.core.errors import ApiError
from conduit.models.article import Article
from conduit.models.comment import Comment
from conduit.models.user import User
from conduit.repositories import blocks, comments
from conduit.services import notifications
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
    """Sıra: makale yorumlara kapalıysa 403, makalenin yazarı yorum yazanı engellediyse 403, sonra alanlar."""
    if article.comments_closed:
        raise ApiError(403, {"comments": ["closed"]})
    if blocks.is_blocking(session, article.author_id, author.id):
        raise ApiError(403, {"comments": ["blocked"]})
    fields = validate_comment_create(body)
    comment = Comment(body=fields["body"], article=article, author=author)
    comments.add(session, comment)
    notifications.commented(session, comment)
    notifications.mentioned(session, comment)
    # Yeniden okuma yapılmaz: o arada silinen yorum için istek baştan çalışıp yorumu ikinci kez yazardı.
    comments.save_and_keep_loaded(session)
    return comment


def list_for(session: Session, article: Article, viewer: User | None) -> list[Comment]:
    """`viewer`ın görebildiği yorumlar: makalenin yazarı hepsini, başkası gizli olmayanları ve kendininkileri."""
    viewer_id = None if viewer is None else viewer.id
    return comments.find_by_article(session, article.id, viewer_id == article.author_id, viewer_id)


def _not_found() -> ApiError:
    return ApiError(404, {"comment": ["not found"]})


def _get(session: Session, article: Article, comment_id: str) -> Comment:
    """Makalenin bu id'li yorumu; yoksa 404."""
    number = _parse_id(comment_id)
    comment = None if number is None else comments.get(session, number)
    if comment is None or comment.article_id != article.id:
        raise _not_found()
    return comment


def update(session: Session, article: Article, user: User, comment_id: str, body: Any) -> Comment:
    """Sıra: yorum bu makalede yoksa 404, sahibi başkasıysa ya da makalenin yazarı sahibini engellediyse 403,
    sonra alanlar.

    Metin aynıysa yorum değişmez.
    """
    comment = _get(session, article, comment_id)
    if comment.author_id != user.id:
        raise ApiError(403, {"comment": ["forbidden"]})
    if blocks.is_blocking(session, article.author_id, user.id):
        raise ApiError(403, {"comment": ["blocked"]})
    fields = validate_comment_create(body)
    # Kilit: yorum bu arada silinmiş olabilir; metin de güncel haliyle karşılaştırılır.
    comment = comments.lock(session, comment.id)
    if comment is None:
        raise _not_found()
    if comment.body != fields["body"]:
        comment.body = fields["body"]
        comment.edited_at = comment.updated_at = datetime.now(UTC)
    comments.save_and_keep_loaded(session)
    return comment


def set_hidden(session: Session, article: Article, user: User, comment_id: str, hidden: bool) -> Comment:
    """Sıra: yorum bu makalede yoksa 404, kullanıcı makalenin yazarı değilse 403."""
    comment = _get(session, article, comment_id)
    if article.author_id != user.id:
        raise ApiError(403, {"comment": ["forbidden"]})
    comment.hidden = hidden
    comments.save(session)
    return comment


def delete(session: Session, article: Article, user: User, comment_id: str) -> None:
    """Sıra: yorum bu makalede yoksa 404, kullanıcı ne yorumun sahibi ne de makalenin yazarıysa 403."""
    comment = _get(session, article, comment_id)
    if user.id not in (comment.author_id, article.author_id):
        raise ApiError(403, {"comment": ["forbidden"]})
    # Sahibi ile makale yazarı aynı anda silebilir: satır bu arada gitmişse `DELETE` hata vermez.
    comments.delete(session, comment)
