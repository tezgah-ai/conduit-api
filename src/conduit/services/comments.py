from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Row
from sqlalchemy.orm import Session

from conduit.core.errors import ApiError
from conduit.models.article import Article
from conduit.models.comment import Comment
from conduit.models.user import User
from conduit.repositories import articles, blocks, comment_likes, comment_reports, comments, users
from conduit.services import notifications
from conduit.services.validation import validate_comment_create, validate_comment_report, validate_pagination

# `comments.id` kolonunun (PostgreSQL integer) alabileceği en büyük değer.
MAX_ID = 2**31 - 1


def _parse_id(value: str) -> int | None:
    """Yorum id'si olabilecek sayı; sayı olmayan ya da aralık dışı değer için `None`."""
    # Çok uzun string `int()` sınırını aşar; önce uzunluğa bakılır.
    if not (value.isascii() and value.isdigit()) or len(value) > len(str(MAX_ID)):
        return None
    number = int(value)
    return number if number <= MAX_ID else None


def _check_can_comment(session: Session, article: Article, author: User) -> None:
    """Makale yorumlara kapalıysa 403, makalenin yazarı yorum yazanı engellediyse 403."""
    if article.comments_closed:
        raise ApiError(403, {"comments": ["closed"]})
    if blocks.is_blocking(session, article.author_id, author.id):
        raise ApiError(403, {"comments": ["blocked"]})


def create(session: Session, article: Article, author: User, body: Any) -> Comment:
    """Sıra: makale yorumlara kapalıysa 403, makalenin yazarı yorum yazanı engellediyse 403, sonra alanlar."""
    _check_can_comment(session, article, author)
    fields = validate_comment_create(body)
    comment = Comment(body=fields["body"], article=article, author=author)
    comments.add(session, comment)
    notified = {notifications.commented(session, comment, notifications.wants_comment(session, article, author))}
    notifications.mentioned(session, comment, notified)
    # Yeniden okuma yapılmaz: o arada silinen yorum için istek baştan çalışıp yorumu ikinci kez yazardı.
    comments.save_and_keep_loaded(session)
    return comment


def reply(session: Session, article: Article, author: User, comment_id: str, body: Any) -> Comment:
    """Sıra: yorum eklemenin 403 kontrolleri, görülebilen yorum yoksa 404, yorum cevapsa 422, sonra alanlar.

    Üst yorum yazma sırasında silinirse veritabanı yazmayı reddeder; istek baştan çalışıp 404 döner.
    """
    _check_can_comment(session, article, author)
    parent = _get_visible(session, article, author, comment_id)
    if parent.parent_id is not None:
        raise ApiError(422, {"comment": ["is a reply"]})
    fields = validate_comment_create(body)
    # Bildirimin alıcısı yorum yazılmadan önce kilitlenir: hesap silme de önce kullanıcıyı, sonra yorumlarını
    # kilitler. Ters sırada iki transaction birbirini beklerdi (deadlock).
    # `comment` tercihi bir kez okunur: `reply` ve `comment` kararları aynı değerden verilir.
    comment_wanted = notifications.wants_comment(session, article, author)
    recipient_id = notifications.reply_recipient(session, article, parent, author, comment_wanted)
    if recipient_id is not None and not users.lock_reference(session, recipient_id):
        raise _not_found()
    comment = Comment(body=fields["body"], article=article, author=author, parent_id=parent.id)
    comments.add(session, comment)
    notified = {notifications.commented(session, comment, comment_wanted), recipient_id}
    if recipient_id is not None:
        notifications.replied(session, comment, recipient_id)
    notifications.mentioned(session, comment, notified, parent.author_id)
    comments.save_and_keep_loaded(session)
    return comment


def list_for(session: Session, article: Article, viewer: User | None) -> list[Comment]:
    """`viewer`ın görebildiği yorumlar: makalenin yazarı hepsini, başkası gizli olmayanları ve kendininkileri."""
    viewer_id = None if viewer is None else viewer.id
    return comments.find_by_article(session, article.id, viewer_id == article.author_id, viewer_id)


def find_own(
    session: Session, user: User, limit: str | None, offset: str | None
) -> tuple[list[Row[tuple[int, str, datetime, bool, str, str, str]]], int]:
    """`user`ın yorum listesinin istenen sayfası ve listedeki toplam yorum sayısı."""
    page_limit, page_offset = validate_pagination(limit, offset)
    return comments.find_page_by_author(session, user.id, page_limit, page_offset)


def _not_found() -> ApiError:
    return ApiError(404, {"comment": ["not found"]})


def _get(session: Session, article: Article, comment_id: str) -> Comment:
    """Makalenin bu id'li yorumu; yoksa 404."""
    number = _parse_id(comment_id)
    comment = None if number is None else comments.get(session, number)
    if comment is None or comment.article_id != article.id:
        raise _not_found()
    return comment


def _get_visible(session: Session, article: Article, viewer: User, comment_id: str) -> Comment:
    """Makalenin `viewer`ın görebildiği bu id'li yorumu; yoksa 404."""
    comment = _get(session, article, comment_id)
    if comment.hidden and viewer.id not in (comment.author_id, article.author_id):
        raise _not_found()
    return comment


def set_liked(session: Session, article: Article, user: User, comment_id: str, liked: bool) -> Comment:
    """Sıra: görülebilen yorum bu makalede yoksa 404, yorum kullanıcınınsa 403. Tekrarlanabilir.

    Yorum ya da kullanıcı yazma sırasında silinirse veritabanı yazmayı reddeder; istek baştan çalışır.
    """
    comment = _get_visible(session, article, user, comment_id)
    if comment.author_id == user.id:
        raise ApiError(403, {"comment": ["forbidden"]})
    # Yazar yazmadan önce yüklenir ve commit sonrası yeniden okunmaz: o arada hesabı silinen yazar cevapta
    # boş kalmaz.
    if comment.author is None:
        raise _not_found()
    change = comment_likes.add if liked else comment_likes.remove
    change(session, user.id, comment.id)
    comments.save_and_keep_loaded(session)
    return comment


def report(session: Session, article: Article, user: User, comment_id: str, body: Any) -> str:
    """Sıra: görülebilen yorum bu makalede yoksa 404, kullanıcı yorumun sahibi ya da makalenin yazarıysa 403,
    neden, daha önce şikâyet edilmişse 422. Kaydedilen nedeni döner.

    Yorum ya da kullanıcı yazma sırasında silinirse veritabanı yazmayı reddeder; istek baştan çalışır.
    """
    comment = _get_visible(session, article, user, comment_id)
    if user.id in (comment.author_id, article.author_id):
        raise ApiError(403, {"comment": ["forbidden"]})
    reason = validate_comment_report(body)
    if not comment_reports.add(session, user.id, comment.id, reason):
        raise ApiError(422, {"report": ["already exists"]})
    session.commit()
    return reason


def _check_article_author(article: Article, user: User) -> None:
    if article.author_id != user.id:
        raise ApiError(403, {"comment": ["forbidden"]})


def open_reports(session: Session, article: Article, user: User) -> dict[int, dict[str, int]]:
    """Açık şikâyeti olan yorum başına neden sayıları, `comment_id` sırasıyla.

    Kullanıcı makalenin yazarı değilse 403.
    """
    _check_article_author(article, user)
    reports: dict[int, dict[str, int]] = {}
    for comment_id, reason, count in comment_reports.open_counts(session, article.id):
        reports.setdefault(comment_id, {})[reason] = count
    return reports


def close_reports(session: Session, article: Article, user: User, comment_id: str) -> None:
    """Sıra: yorum bu makalede yoksa 404, kullanıcı makalenin yazarı değilse 403. Tekrarlanabilir."""
    comment = _get(session, article, comment_id)
    _check_article_author(article, user)
    comment_reports.close(session, comment.id)
    session.commit()


def reported_ids(session: Session, viewer: User | None, comment_ids: Iterable[int]) -> set[int]:
    """`comment_ids` içinden `viewer`ın şikâyet ettikleri; oturum yoksa (`None`) boş."""
    ids = set(comment_ids)
    if viewer is None or not ids:
        return set()
    return comment_reports.reported_among(session, viewer.id, ids)


def like_counts(session: Session, comment_ids: Iterable[int]) -> dict[int, int]:
    """Yorum başına beğenen kullanıcı sayısı; hiç beğenilmemiş yorum sözlükte yer almaz."""
    ids = set(comment_ids)
    if not ids:
        return {}
    return comment_likes.counts_by_comment(session, ids)


def liked_ids(session: Session, viewer: User | None, comment_ids: Iterable[int]) -> set[int]:
    """`comment_ids` içinden `viewer`ın beğendikleri; oturum yoksa (`None`) boş."""
    ids = set(comment_ids)
    if viewer is None or not ids:
        return set()
    return comment_likes.liked_among(session, viewer.id, ids)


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
    """Sıra: yorum bu makalede yoksa 404, kullanıcı makalenin yazarı değilse 403.

    Yorum yazma sırasında silinirse veritabanı yazmayı reddeder; istek baştan çalışıp 404 döner.
    """
    comment = _get(session, article, comment_id)
    _check_article_author(article, user)
    # Kilit: aynı anda süren seçme beklenir ve `picked` güncel haliyle okunur.
    comment = comments.lock(session, comment.id)
    if comment is None:
        raise _not_found()
    # Yazar yazmadan önce yüklenir ve commit sonrası yeniden okunmaz: o arada hesabı silinen yazar cevapta
    # boş kalmaz.
    if comment.author is None:
        raise _not_found()
    comment.hidden = hidden
    if hidden and comment.picked:
        comment.picked = False
        notifications.unpicked(session, comment.id)
    comments.save_and_keep_loaded(session)
    return comment


def set_picked(session: Session, article: Article, user: User, comment_id: str, picked: bool) -> Comment:
    """Sıra: yorum bu makalede yoksa 404, kullanıcı makalenin yazarı değilse 403; seçerken yorum cevapsa ya da
    gizliyse 422. Tekrarlanabilir.
    """
    comment = _get(session, article, comment_id)
    _check_article_author(article, user)
    # Kilit sırası hesap silmeninkiyle aynıdır (makale, kullanıcı, yorum); ters sırada deadlock olurdu.
    # Makale kilidi aynı makalenin seçme isteklerini sıraya sokar.
    if not articles.lock_for_pick(session, article.id):
        raise ApiError(404, {"article": ["not found"]})
    if not users.lock_reference(session, comment.author_id):
        raise _not_found()
    comment = comments.lock(session, comment.id)
    # Yazar yazmadan önce yüklenir ve commit sonrası yeniden okunmaz: o arada hesabı silinen yazar cevapta
    # boş kalmaz.
    if comment is None or comment.author is None:
        raise _not_found()
    if picked:
        if comment.parent_id is not None:
            raise ApiError(422, {"comment": ["is a reply"]})
        if comment.hidden:
            raise ApiError(422, {"comment": ["is hidden"]})
        if not comment.picked:
            # Eski seçim yenisi yazılmadan kaldırılır: makalede tek seçim olabilir.
            for previous_id in comments.unpick_all(session, article.id):
                notifications.unpicked(session, previous_id)
            comment.picked = True
            notifications.picked(session, comment, user.id)
    elif comment.picked:
        comment.picked = False
        notifications.unpicked(session, comment.id)
    comments.save_and_keep_loaded(session)
    return comment


def delete(session: Session, article: Article, user: User, comment_id: str) -> None:
    """Sıra: yorum bu makalede yoksa 404, kullanıcı ne yorumun sahibi ne de makalenin yazarıysa 403."""
    comment = _get(session, article, comment_id)
    if user.id not in (comment.author_id, article.author_id):
        raise ApiError(403, {"comment": ["forbidden"]})
    # Sahibi ile makale yazarı aynı anda silebilir: satır bu arada gitmişse `DELETE` hata vermez.
    comments.delete(session, comment)
