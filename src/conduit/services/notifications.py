"""Bildirimler.

Eylemlere bağlı oluşturma ve silme fonksiyonları commit etmez: çağıran, eylemle birlikte commit eder.
"""
from datetime import date

from sqlalchemy.orm import Session

from conduit.models.announcement import Announcement
from conduit.models.article import Article
from conduit.models.article_recommendation import ArticleRecommendation
from conduit.models.comment import Comment
from conduit.models.notification import Notification
from conduit.models.question import Question
from conduit.models.typo_suggestion import TypoSuggestion
from conduit.models.user import User
from conduit.repositories import articles, blocks, notifications, users
from conduit.services.mentions import find_candidate_batches
from conduit.services.validation import validate_pagination

# Bir yorumda etiket bildirimi alan en fazla kullanıcı sayısı.
MAX_MENTIONS = 10


def suggested(session: Session, article: Article, suggestion: TypoSuggestion) -> None:
    """Makale yazarına yazım önerisi bildirimi; tercihlerle kapatılamaz."""
    notifications.add(
        session, article.author_id, suggestion.sender_id, "suggestion", article.id, suggestion_id=suggestion.id
    )


def suggestion_answered(session: Session, article: Article, suggestion: TypoSuggestion, answer: str) -> None:
    """Gönderene cevap bildirimi; tercihlerle kapatılamaz. Gönderen yazarı engellediyse oluşmaz."""
    if not blocks.is_blocking(session, suggestion.sender_id, article.author_id):
        kind = f"suggestion_{answer}"
        notifications.add(
            session, suggestion.sender_id, article.author_id, kind, article.id, suggestion_id=suggestion.id
        )


def _receives(session: Session, user_id: int, kind: str) -> bool:
    """Kullanıcının `kind` bildirim türü açık mı?"""
    return bool(users.ids_receiving(session, kind, {user_id}))


def recommended(session: Session, recommendation: ArticleRecommendation) -> None:
    """Alıcıya öneri bildirimi; alıcı `recommendation` türünü kapattıysa oluşmaz."""
    if _receives(session, recommendation.recipient_id, "recommendation"):
        notifications.add(
            session,
            recommendation.recipient_id,
            recommendation.sender_id,
            "recommendation",
            recommendation.article_id,
            recommendation_id=recommendation.id,
        )


def asked(session: Session, question: Question) -> None:
    """Yazara soru bildirimi; tercihlerle kapatılamaz."""
    notifications.add(session, question.author_id, question.asker_id, "question", question_id=question.id)


def answered(session: Session, question: Question) -> None:
    """Sorana cevap bildirimi; tercihlerle kapatılamaz. Soran yazarı engellediyse oluşmaz."""
    if not blocks.is_blocking(session, question.asker_id, question.author_id):
        notifications.add(session, question.asker_id, question.author_id, "answer", question_id=question.id)


def announced(session: Session, announcement: Announcement) -> None:
    notifications.add_for_announcement(session, announcement)


def announcement_deleted(session: Session, announcement: Announcement) -> None:
    notifications.remove_announcement(session, announcement.id)


def goal_reached(session: Session, user: User, before: int, after: int, week: date) -> None:
    """Haftalık sayıyı hedefin altından hedefe çıkaran okumanın bildirimi; haftada en çok bir kez.

    Kullanıcı satırı çağıranca kilitlenmiş olmalıdır.
    """
    if notifications.add_for_goal(session, user.id, before, after, week):
        user.goal_notified_week = week


def followed(session: Session, follower: User, followed_user: User) -> None:
    if _receives(session, followed_user.id, "follow"):
        notifications.add(session, followed_user.id, follower.id, "follow")


def favorited(session: Session, user: User, article: Article) -> None:
    """Yazarın kendi favorisi ve yazarın engellediği kullanıcının favorisi bildirilmez."""
    if (
        article.author_id != user.id
        and not blocks.is_blocking(session, article.author_id, user.id)
        and _receives(session, article.author_id, "favorite")
    ):
        notifications.add(session, article.author_id, user.id, "favorite", article.id)


def wants_comment(session: Session, article: Article, author: User) -> bool:
    """Makale yazarı `author`ın yorumu için `comment` bildirimi alacak mı?

    Yazarın kendi yorumu bildirilmez.
    """
    return article.author_id != author.id and _receives(session, article.author_id, "comment")


def commented(session: Session, comment: Comment, wanted: bool) -> int | None:
    """Makale yazarına yorum bildirimi; bildirilen kullanıcıyı, bildirim oluşmadıysa `None` döner.

    `wanted`, `wants_comment` sonucudur: tercih burada yeniden okunmaz.
    """
    if not wanted:
        return None
    recipient_id = comment.article.author_id
    notifications.add(session, recipient_id, comment.author_id, "comment", comment.article_id, comment.id)
    return recipient_id


def reply_recipient(
    session: Session, article: Article, parent: Comment, author: User, comment_wanted: bool
) -> int | None:
    """`author`ın `parent` yorumuna cevabı için `reply` bildirimi alacak kullanıcı; yoksa `None`.

    Kendi yorumuna cevap ve yorum sahibinin engellediği kullanıcının cevabı bildirilmez. Yorum sahibi makalenin
    yazarıysa ve `comment` türü açıksa (`comment_wanted`) yalnızca yorum bildirimini alır.
    """
    if parent.author_id == author.id or blocks.is_blocking(session, parent.author_id, author.id):
        return None
    if parent.author_id == article.author_id and comment_wanted:
        return None
    return parent.author_id if _receives(session, parent.author_id, "reply") else None


def replied(session: Session, comment: Comment, recipient_id: int) -> None:
    notifications.add(session, recipient_id, comment.author_id, "reply", comment.article_id, comment.id)


def mentioned(
    session: Session, comment: Comment, notified: set[int | None], replied_to_id: int | None = None
) -> None:
    """Yorumda etiketlenen kullanıcılara `mention` bildirimi.

    Yorumu yazan, onu engelleyenler, `mention` türünü kapatanlar ve bu yorum için başka bildirim alanlar
    (`notified`) atlanır. Makalenin yazarı ile cevaplanan yorumun sahibi (`replied_to_id`) sınıra girmez;
    ötekilerden metindeki ilk `MAX_MENTIONS` kullanıcı bildirim alır.
    """
    unlimited = {comment.article.author_id, replied_to_id} - {None}
    skipped = notified | {comment.author_id}
    # Etiketi henüz aranan sınırsız alıcılar.
    pending = unlimited - skipped
    if pending:
        pending = users.ids_receiving(session, "mention", pending)
    extra: set[int] = set()
    # `dict` metindeki sırayı korur ve tekrarları birler.
    recipients: dict[int, None] = {}
    for batch in find_candidate_batches(comment.body):
        names = list({name for options in batch for name in options})
        ids = users.lock_ids_by_usernames_ignoring_case(session, names)
        # Her etiket eşleşen en uzun ada gider.
        matched = (next((ids[name] for name in options if name in ids), None) for options in batch)
        found = [i for i in matched if i is not None and i not in skipped]
        if found:
            blockers = blocks.blockers_among(session, comment.author_id, set(found))
            enabled = users.ids_receiving(session, "mention", set(found)) - blockers
            extra |= pending & enabled
            pending -= set(found)
            recipients.update(dict.fromkeys(i for i in found if i in enabled and i not in unlimited))
        if len(recipients) >= MAX_MENTIONS and not pending:
            break
    for recipient_id in [*sorted(extra), *list(recipients)[:MAX_MENTIONS]]:
        notifications.add(session, recipient_id, comment.author_id, "mention", comment.article_id, comment.id)


def picked(session: Session, comment: Comment, picker_id: int) -> None:
    """Seçilen yorumun sahibine `pick` bildirimi.

    Kendi yorumunu seçmek ve sahibi seçeni engellemiş yorumu seçmek bildirilmez.
    """
    if comment.author_id != picker_id and not blocks.is_blocking(session, comment.author_id, picker_id):
        notifications.add(session, comment.author_id, picker_id, "pick", comment.article_id, comment.id)


def unpicked(session: Session, comment_id: int) -> None:
    notifications.remove_pick(session, comment_id)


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
