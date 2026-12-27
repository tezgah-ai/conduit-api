"""Bildirimler.

Eylemlere bağlı oluşturma ve silme fonksiyonları commit etmez: çağıran, eylemle birlikte commit eder.
"""
from sqlalchemy.orm import Session

from conduit.models.article import Article
from conduit.models.comment import Comment
from conduit.models.notification import Notification
from conduit.models.user import User
from conduit.repositories import articles, blocks, notifications, users
from conduit.services.mentions import find_candidate_batches
from conduit.services.validation import validate_pagination

# Bir yorumda etiket bildirimi alan en fazla kullanıcı sayısı.
MAX_MENTIONS = 10


def followed(session: Session, follower: User, followed_user: User) -> None:
    notifications.add(session, followed_user.id, follower.id, "follow")


def favorited(session: Session, user: User, article: Article) -> None:
    """Yazarın kendi favorisi ve yazarın engellediği kullanıcının favorisi bildirilmez."""
    if article.author_id != user.id and not blocks.is_blocking(session, article.author_id, user.id):
        notifications.add(session, article.author_id, user.id, "favorite", article.id)


def commented(session: Session, comment: Comment) -> None:
    """Yazarın kendi yorumu bildirilmez."""
    recipient_id = comment.article.author_id
    if recipient_id != comment.author_id:
        notifications.add(session, recipient_id, comment.author_id, "comment", comment.article_id, comment.id)


def reply_recipient(session: Session, article: Article, parent: Comment, author: User) -> int | None:
    """`author`ın `parent` yorumuna cevabı için `reply` bildirimi alacak kullanıcı; yoksa `None`.

    Kendi yorumuna cevap, makalenin yazarının yorumuna cevap (yorum bildirimini alır) ve yorum sahibinin
    engellediği kullanıcının cevabı bildirilmez.
    """
    if parent.author_id in (author.id, article.author_id) or blocks.is_blocking(session, parent.author_id, author.id):
        return None
    return parent.author_id


def replied(session: Session, comment: Comment, recipient_id: int) -> None:
    notifications.add(session, recipient_id, comment.author_id, "reply", comment.article_id, comment.id)


def mentioned(session: Session, comment: Comment, replied_to_id: int | None = None) -> None:
    """Yorumda etiketlenen ilk `MAX_MENTIONS` kullanıcının her birine bir bildirim.

    Yorumu yazan, onu engelleyenler, makalenin yazarı (yorum bildirimini alır) ve cevaplanan yorumun sahibi
    (`replied_to_id`; cevap bildirimini alır) atlanır ve sınıra girmez.
    """
    skipped = {comment.author_id, comment.article.author_id, replied_to_id}
    # `dict` metindeki sırayı korur ve tekrarları birler.
    recipients: dict[int, None] = {}
    for batch in find_candidate_batches(comment.body):
        names = list({name for options in batch for name in options})
        ids = users.lock_ids_by_usernames_ignoring_case(session, names)
        # Her etiket eşleşen en uzun ada gider.
        matched = (next((ids[name] for name in options if name in ids), None) for options in batch)
        found = [i for i in matched if i is not None and i not in skipped]
        blockers = blocks.blockers_among(session, comment.author_id, set(found)) if found else set()
        recipients.update(dict.fromkeys(i for i in found if i not in blockers))
        if len(recipients) >= MAX_MENTIONS:
            break
    for recipient_id in list(recipients)[:MAX_MENTIONS]:
        notifications.add(session, recipient_id, comment.author_id, "mention", comment.article_id, comment.id)


def unfollowed(session: Session, follower: User, followed_user: User) -> None:
    notifications.remove_follow(session, followed_user.id, follower.id)


def unfavorited(session: Session, user: User, article: Article) -> None:
    notifications.remove_favorite(session, user.id, article.id)


def page(session: Session, user: User, limit: str | None, offset: str | None) -> tuple[list[Notification], int, int]:
    """`user`ın bildirimlerinin istenen sayfası, toplam sayı ve okunmamış sayı."""
    page_limit, page_offset = validate_pagination(limit, offset)
    articles.publish_due(session)
    found = notifications.find_by_recipient(session, user.id, page_limit, page_offset)
    total, unread = notifications.counts(session, user.id)
    return found, total, unread


def mark_all_read(session: Session, user: User) -> None:
    articles.publish_due(session)
    notifications.mark_all_read(session, user.id)
