"""Bir kullanıcının dışa aktarılan kayıtları. Silinmiş makaleler ve onlara bağlı kayıtlar dahil değildir.

Her liste, bağlı makaleyi ve kullanıcıyı da getiren tek sorgudur: sorgu sayısı kayıt sayısıyla artmaz ve okuma
sırasında silinen bir kayıt sonradan yeniden aranmaz.
"""
from sqlalchemy import Row, and_, select
from sqlalchemy.orm import Session

from conduit.models.article import Article
from conduit.models.article_highlight import ArticleHighlight
from conduit.models.article_note import ArticleNote
from conduit.models.article_reaction import ArticleReaction
from conduit.models.author_mute import AuthorMute
from conduit.models.block import Block
from conduit.models.comment import Comment
from conduit.models.comment_like import CommentLike
from conduit.models.comment_report import CommentReport
from conduit.models.favorite import Favorite
from conduit.models.follow import Follow
from conduit.models.notification import Notification
from conduit.models.pin import Pin
from conduit.models.poll import Poll, PollOption, PollVote
from conduit.models.read import ArticleRead
from conduit.models.read_later import ReadLater
from conduit.models.reading_list import ReadingList, ReadingListItem
from conduit.models.reading_progress import ReadingProgress
from conduit.models.tag_follow import TagFollow
from conduit.models.tag_mute import TagMute
from conduit.models.typo_suggestion import TypoSuggestion
from conduit.models.user import User
from conduit.repositories.notifications import visible


def articles(session: Session, user_id: int) -> list[Article]:
    """Taslaklar dahil kullanıcının makaleleri, eskiden yeniye."""
    query = (
        select(Article)
        .where(Article.author_id == user_id, Article.deleted_at.is_(None))
        .order_by(Article.created_at, Article.id)
    )
    return list(session.scalars(query))


def polls(session: Session, user_id: int) -> dict[int, tuple[str, list[str]]]:
    """Kullanıcının makalelerindeki anketlerin sorusu ve sıralı seçenekleri, makale `id`si başına."""
    query = (
        select(Poll.article_id, Poll.question, PollOption.text)
        .join(PollOption, PollOption.poll_id == Poll.id)
        .join(Article, Article.id == Poll.article_id)
        .where(Article.author_id == user_id, Article.deleted_at.is_(None))
        .order_by(Poll.article_id, PollOption.position)
    )
    found: dict[int, tuple[str, list[str]]] = {}
    for article_id, question, text in session.execute(query):
        found.setdefault(article_id, (question, []))[1].append(text)
    return found


def poll_votes(session: Session, user_id: int) -> list[Row[tuple[str, str, str, str]]]:
    """Kullanıcının oylarının soru, seçenek ve makalenin `slug`, `title` değerleri, eski makaleden yeniye."""
    query = (
        select(Poll.question, PollOption.text, Article.slug, Article.title)
        .join(PollVote, PollVote.poll_id == Poll.id)
        .join(PollOption, PollOption.id == PollVote.option_id)
        .join(Article, Article.id == Poll.article_id)
        .where(PollVote.user_id == user_id, Article.deleted_at.is_(None))
        .order_by(Article.created_at, Article.id)
    )
    return list(session.execute(query))


def comments(session: Session, user_id: int) -> list[Row[tuple[Comment, str, str]]]:
    """Gizlenenler dahil kullanıcının yorumları ve makalelerinin `slug`, `title` değerleri, eskiden yeniye."""
    query = (
        select(Comment, Article.slug, Article.title)
        .join(Comment.article)
        .where(Comment.author_id == user_id, Article.deleted_at.is_(None))
        .order_by(Comment.created_at, Comment.id)
    )
    return list(session.execute(query))


def liked_comments(session: Session, user_id: int) -> list[Row[tuple[int, str, str]]]:
    """Beğenilen yorumların `id` ve makalelerinin `slug`, `title` değerleri, eski yorumdan yeniye."""
    query = (
        select(Comment.id, Article.slug, Article.title)
        .join(Comment.article)
        .join(CommentLike, CommentLike.comment_id == Comment.id)
        .where(CommentLike.user_id == user_id, Article.deleted_at.is_(None))
        .order_by(Comment.created_at, Comment.id)
    )
    return list(session.execute(query))


def comment_reports(session: Session, user_id: int) -> list[Row[tuple[int, str, str, str]]]:
    """Gönderilen şikâyetlerin yorum `id`si, nedeni ve makalenin `slug`, `title` değerleri, eski yorumdan yeniye.

    Kapatılan şikâyetler ve gizlenen yorumların şikâyetleri dahildir.
    """
    query = (
        select(Comment.id, CommentReport.reason, Article.slug, Article.title)
        .join(Comment.article)
        .join(CommentReport, CommentReport.comment_id == Comment.id)
        .where(CommentReport.user_id == user_id, Article.deleted_at.is_(None))
        .order_by(Comment.created_at, Comment.id)
    )
    return list(session.execute(query))


def typo_suggestions(session: Session, user_id: int) -> list[Row[tuple[TypoSuggestion, str, str]]]:
    """Gönderilen yazım önerileri ve makalelerinin `slug`, `title` değerleri, eskiden yeniye."""
    query = (
        select(TypoSuggestion, Article.slug, Article.title)
        .join(Article, Article.id == TypoSuggestion.article_id)
        .where(TypoSuggestion.sender_id == user_id, Article.deleted_at.is_(None))
        .order_by(TypoSuggestion.created_at, TypoSuggestion.id)
    )
    return list(session.execute(query))


def favorites(session: Session, user_id: int) -> list[Row[tuple[str, str]]]:
    """Favorilenen makalelerin `(slug, title)` değerleri."""
    query = (
        select(Article.slug, Article.title)
        .join(Favorite, Favorite.article_id == Article.id)
        .where(Favorite.user_id == user_id, Article.deleted_at.is_(None))
        .order_by(Article.created_at, Article.id)
    )
    return list(session.execute(query))


def reactions(session: Session, user_id: int) -> list[Row[tuple[str, str, str]]]:
    """Kullanıcının tepkilerinin türü ve makalelerinin `slug`, `title` değerleri, eski makaleden yeniye."""
    query = (
        select(ArticleReaction.type, Article.slug, Article.title)
        .join(Article, Article.id == ArticleReaction.article_id)
        .where(ArticleReaction.user_id == user_id, Article.deleted_at.is_(None))
        .order_by(Article.created_at, Article.id)
    )
    return list(session.execute(query))


def read_articles(session: Session, user_id: int) -> list[Row[tuple[str, str]]]:
    """Oturumluyken okunan makalelerin `(slug, title)` değerleri."""
    query = (
        select(Article.slug, Article.title)
        .join(ArticleRead, ArticleRead.article_id == Article.id)
        .where(ArticleRead.user_id == user_id, Article.deleted_at.is_(None))
        .order_by(ArticleRead.id)
    )
    return list(session.execute(query))


def read_later_articles(session: Session, user_id: int) -> list[Row[tuple[str, str]]]:
    """Okuma listesindeki makalelerin `(slug, title)` değerleri, son kaydedilen önce."""
    query = (
        select(Article.slug, Article.title)
        .join(ReadLater, ReadLater.article_id == Article.id)
        # Taslaklar okuma listesindeki gibi dışarıda kalır.
        .where(ReadLater.user_id == user_id, Article.draft.is_(False), Article.deleted_at.is_(None))
        .order_by(ReadLater.created_at.desc(), Article.id.desc())
    )
    return list(session.execute(query))


def reading_lists(session: Session, user_id: int) -> list[tuple[str, list[tuple[str, str]]]]:
    """Listelerin adı ve yazılarının `(slug, title)` değerleri; ilk açılan liste ve son eklenen yazı önce."""
    visible = and_(Article.id == ReadingListItem.article_id, Article.draft.is_(False), Article.deleted_at.is_(None))
    query = (
        select(ReadingList.id, ReadingList.name, Article.slug, Article.title)
        # Outer join: boş liste de döner; görünmeyen yazının satırında `slug` boştur.
        .outerjoin(ReadingListItem, ReadingListItem.list_id == ReadingList.id)
        .outerjoin(Article, visible)
        .where(ReadingList.user_id == user_id)
        .order_by(ReadingList.created_at, ReadingList.id, ReadingListItem.created_at.desc(), Article.id.desc())
    )
    found: dict[int, tuple[str, list[tuple[str, str]]]] = {}
    for list_id, name, slug, title in session.execute(query):
        _, items = found.setdefault(list_id, (name, []))
        if slug is not None:
            items.append((slug, title))
    return list(found.values())


def reading_progress(session: Session, user_id: int) -> list[Row[tuple[str, str, int]]]:
    """İlerlemesi olan makalelerin `(slug, title, progress)` değerleri."""
    query = (
        select(Article.slug, Article.title, ReadingProgress.progress)
        .join(ReadingProgress, ReadingProgress.article_id == Article.id)
        .where(ReadingProgress.user_id == user_id, Article.deleted_at.is_(None))
        .order_by(Article.created_at, Article.id)
    )
    return list(session.execute(query))


def article_notes(session: Session, user_id: int) -> list[Row[tuple[str, str, str]]]:
    """Notların makale `slug`, `title` ve not metni değerleri, `slug` sırasıyla."""
    query = (
        select(Article.slug, Article.title, ArticleNote.body)
        .join(ArticleNote, ArticleNote.article_id == Article.id)
        .where(ArticleNote.user_id == user_id, Article.deleted_at.is_(None))
        .order_by(Article.slug)
    )
    return list(session.execute(query))


def highlights(session: Session, user_id: int) -> list[Row[tuple[str, str, str]]]:
    """Saklanan cümlelerin makale `slug`, `title` ve metin değerleri, `slug` ve sonra saklanma sırasıyla."""
    query = (
        select(Article.slug, Article.title, ArticleHighlight.text)
        .join(ArticleHighlight, ArticleHighlight.article_id == Article.id)
        .where(ArticleHighlight.user_id == user_id, Article.deleted_at.is_(None))
        .order_by(Article.slug, ArticleHighlight.id)
    )
    return list(session.execute(query))


def pinned_article(session: Session, user_id: int) -> Row[tuple[str, str]] | None:
    """Sabit makalenin `(slug, title)` değerleri; sabit makale yoksa `None`."""
    query = (
        select(Article.slug, Article.title)
        .join(Pin, Pin.article_id == Article.id)
        .where(Pin.user_id == user_id, Article.deleted_at.is_(None))
    )
    return session.execute(query).one_or_none()


def following(session: Session, user_id: int) -> list[str]:
    """Takip edilen kullanıcıların adları."""
    query = (
        select(User.username)
        .join(Follow, Follow.followed_id == User.id)
        .where(Follow.follower_id == user_id)
        .order_by(User.username)
    )
    return list(session.scalars(query))


def followed_tags(session: Session, user_id: int) -> list[str]:
    """Takip edilen etiketler."""
    query = select(TagFollow.tag).where(TagFollow.follower_id == user_id).order_by(TagFollow.tag)
    return list(session.scalars(query))


def muted_tags(session: Session, user_id: int) -> list[str]:
    """Susturulan etiketler."""
    query = select(TagMute.tag).where(TagMute.user_id == user_id).order_by(TagMute.tag)
    return list(session.scalars(query))


def muted_authors(session: Session, user_id: int) -> list[str]:
    """Sessize alınan yazarların adları."""
    query = (
        select(User.username)
        .join(AuthorMute, AuthorMute.muted_id == User.id)
        .where(AuthorMute.muter_id == user_id)
        .order_by(User.username)
    )
    return list(session.scalars(query))


def followers(session: Session, user_id: int) -> list[str]:
    """Takipçilerin adları."""
    query = (
        select(User.username)
        .join(Follow, Follow.follower_id == User.id)
        .where(Follow.followed_id == user_id)
        .order_by(User.username)
    )
    return list(session.scalars(query))


def blocked_users(session: Session, user_id: int) -> list[str]:
    """Engellenen kullanıcıların adları; kullanıcıyı engelleyenler dahil değildir."""
    query = (
        select(User.username)
        .join(Block, Block.blocked_id == User.id)
        .where(Block.blocker_id == user_id)
        .order_by(User.username)
    )
    return list(session.scalars(query))


def notifications(session: Session, user_id: int) -> list[Row[tuple[Notification, str, str | None, str | None]]]:
    """Bildirimler, eylemi yapanın adı ve varsa makalenin `slug`, `title` değerleri, eskiden yeniye."""
    query = (
        select(Notification, User.username, Article.slug, Article.title)
        .join(Notification.actor)
        .outerjoin(Notification.article)
        .where(Notification.recipient_id == user_id, visible())
        .order_by(Notification.created_at, Notification.id)
    )
    return list(session.execute(query))
