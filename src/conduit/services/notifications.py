"""Bildirimler.

Eylemlere bağlı oluşturma ve silme fonksiyonları commit etmez: çağıran, eylemle birlikte commit eder.
"""
from sqlalchemy.orm import Session

from conduit.models.article import Article
from conduit.models.comment import Comment
from conduit.models.notification import Notification
from conduit.models.user import User
from conduit.repositories import notifications, users
from conduit.services.mentions import find_candidates
from conduit.services.validation import validate_pagination

# Bir yorumda etiket bildirimi alan en fazla kullanıcı sayısı.
MAX_MENTIONS = 10


def followed(session: Session, follower: User, followed_user: User) -> None:
    notifications.add(session, followed_user.id, follower.id, "follow")


def favorited(session: Session, user: User, article: Article) -> None:
    """Yazarın kendi favorisi bildirilmez."""
    if article.author_id != user.id:
        notifications.add(session, article.author_id, user.id, "favorite", article.id)


def commented(session: Session, comment: Comment) -> None:
    """Yazarın kendi yorumu bildirilmez."""
    recipient_id = comment.article.author_id
    if recipient_id != comment.author_id:
        notifications.add(session, recipient_id, comment.author_id, "comment", comment.article_id, comment.id)


def mentioned(session: Session, comment: Comment) -> None:
    """Yorumda etiketlenen ilk `MAX_MENTIONS` kullanıcının her birine bir bildirim.

    Yorumu yazan ve makalenin yazarı (yorum bildirimini alır) atlanır ve sınıra girmez.
    """
    candidates = find_candidates(comment.body)
    if not candidates:
        return
    names = list({name for options in candidates for name in options})
    ids = users.lock_ids_by_usernames_ignoring_case(session, names)
    skipped = {comment.author_id, comment.article.author_id}
    # Her etiket eşleşen en uzun ada gider.
    matched = (next((ids[name] for name in options if name in ids), None) for options in candidates)
    # `dict` metindeki sırayı korur ve tekrarları birler.
    recipients = dict.fromkeys(user_id for user_id in matched if user_id is not None and user_id not in skipped)
    for recipient_id in list(recipients)[:MAX_MENTIONS]:
        notifications.add(session, recipient_id, comment.author_id, "mention", comment.article_id, comment.id)


def unfollowed(session: Session, follower: User, followed_user: User) -> None:
    notifications.remove_follow(session, followed_user.id, follower.id)


def unfavorited(session: Session, user: User, article: Article) -> None:
    notifications.remove_favorite(session, user.id, article.id)


def page(session: Session, user: User, limit: str | None, offset: str | None) -> tuple[list[Notification], int, int]:
    """`user`ın bildirimlerinin istenen sayfası, toplam sayı ve okunmamış sayı."""
    page_limit, page_offset = validate_pagination(limit, offset)
    found = notifications.find_by_recipient(session, user.id, page_limit, page_offset)
    total, unread = notifications.counts(session, user.id)
    return found, total, unread


def mark_all_read(session: Session, user: User) -> None:
    notifications.mark_all_read(session, user.id)
