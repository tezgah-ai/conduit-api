from datetime import UTC, date, datetime

from sqlalchemy import ColumnElement, Row, and_, delete, exists, false, func, literal, or_, select, union, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, joinedload, selectinload

from conduit.models.announcement import Announcement
from conduit.models.article import Article
from conduit.models.block import Block
from conduit.models.follow import Follow
from conduit.models.notification import Notification
from conduit.models.series_follow import SeriesFollow
from conduit.models.user import User


def add(
    session: Session,
    recipient_id: int,
    actor_id: int,
    kind: str,
    article_id: int | None = None,
    comment_id: int | None = None,
    suggestion_id: int | None = None,
    recommendation_id: int | None = None,
) -> None:
    """Aynı takip ya da favorinin kaydı varsa bir şey değişmez. Commit etmez: eylemle aynı transaction'dadır."""
    query = insert(Notification).values(
        recipient_id=recipient_id,
        actor_id=actor_id,
        type=kind,
        article_id=article_id,
        comment_id=comment_id,
        suggestion_id=suggestion_id,
        recommendation_id=recommendation_id,
    )
    session.execute(query.on_conflict_do_nothing())


def add_for_reminders(session: Session, reminders: list[Row[tuple[int, int, datetime]]]) -> None:
    """Her `(user_id, article_id, remind_at)` için kullanıcının kendisine `reminder` bildirimi; tek sorgu.

    `created_at` hatırlatma anıdır. Commit etmez: hatırlatmanın silinmesiyle aynı transaction'dadır.
    """
    rows = [
        {
            "recipient_id": user_id,
            "actor_id": user_id,
            "type": "reminder",
            "article_id": article_id,
            "created_at": remind_at,
            "read": False,
        }
        for user_id, article_id, remind_at in reminders
    ]
    session.execute(insert(Notification).values(rows))


def add_for_goal(session: Session, user_id: int, before: int, after: int, week: date) -> bool:
    """Haftalık sayı `before`dan `after`a çıkarken hedefe ulaşıldıysa `goal` bildirimi yazar; tek sorgu.

    Hedef yoksa, `goal` türü kapalıysa ya da `week` haftasının bildirimi oluşturulduysa yazmaz.
    Yazdıysa `True` döner. Commit etmez.
    """
    created_at = literal(datetime.now(UTC), Notification.created_at.type)
    rows = select(User.id, User.id, literal("goal"), created_at, false()).where(
        User.id == user_id,
        User.notify_goal.is_(True),
        User.weekly_reading_goal > before,
        User.weekly_reading_goal <= after,
        User.goal_notified_week.is_distinct_from(week),
    )
    columns = ["recipient_id", "actor_id", "type", "created_at", "read"]
    query = insert(Notification).from_select(columns, rows).returning(Notification.id)
    return session.scalars(query).first() is not None


def add_for_followers(session: Session, article_ids: list[int]) -> None:
    """Her makale için yazarının ve serisinin takipçilerine `article` bildirimi yazar; tek sorgu.

    İkisini de takip eden tek bildirim alır; `article` türünü kapatan almaz.`created_at` makaleninkidir (yayın anı). Alıcılar transaction
    sonuna kadar silinemez: hesabı aynı anda silinen takipçi beklenir ve atlanır. Commit etmez: yayımlamayla
    aynı transaction'dadır.
    """
    published = Article.id.in_(article_ids)
    of_author = select(Article.id.label("article_id"), Follow.follower_id).join(
        Follow, Follow.followed_id == Article.author_id
    )
    of_series = select(Article.id.label("article_id"), SeriesFollow.follower_id).join(
        SeriesFollow,
        (SeriesFollow.author_id == Article.author_id) & (SeriesFollow.series_key == Article.series_key),
    )
    # `union` her makalede alıcıyı bir kez tutar.
    recipients = union(of_author.where(published), of_series.where(published)).subquery()
    rows = (
        select(
            recipients.c.follower_id, Article.author_id, literal("article"), Article.id, Article.created_at, false()
        )
        .select_from(recipients)
        .join(Article, Article.id == recipients.c.article_id)
        .join(User, User.id == recipients.c.follower_id)
        .where(User.notify_article.is_(True))
        .with_for_update(read=True, key_share=True, of=User)
    )
    columns = ["recipient_id", "actor_id", "type", "article_id", "created_at", "read"]
    session.execute(insert(Notification).from_select(columns, rows).on_conflict_do_nothing())


def add_for_searches(session: Session, article_ids: list[int], has_matching_search: ColumnElement[bool]) -> None:
    """Her makale için, ona uyan açık araması olan kullanıcılara `search` bildirimi yazar; tek sorgu.

    `has_matching_search`, `Article` ve `User` satırlarına bağlı eşleşme koşuludur. Yazarın kendisi, o makalenin
    `article` bildirimini alan ve yazarla arasında iki yönden birinde engel olan kullanıcı atlanır; bu yüzden
    `add_for_followers`tan sonra çağrılır. `created_at`, kilit ve transaction kuralları onunkilerle aynıdır.
    """
    followed = exists().where(
        Notification.type == "article",
        Notification.recipient_id == User.id,
        Notification.article_id == Article.id,
    )
    blocked = exists().where(
        or_(
            and_(Block.blocker_id == User.id, Block.blocked_id == Article.author_id),
            and_(Block.blocker_id == Article.author_id, Block.blocked_id == User.id),
        )
    )
    rows = (
        select(User.id, Article.author_id, literal("search"), Article.id, Article.created_at, false())
        .select_from(Article)
        .join(User, User.id != Article.author_id)
        .where(Article.id.in_(article_ids), has_matching_search, ~followed, ~blocked)
        .with_for_update(read=True, key_share=True, of=User)
    )
    columns = ["recipient_id", "actor_id", "type", "article_id", "created_at", "read"]
    session.execute(insert(Notification).from_select(columns, rows).on_conflict_do_nothing())


def add_for_announcement(session: Session, announcement: Announcement) -> None:
    """Yazarın `announcement` türü açık takipçilerine bildirim yazar; tek sorgu.

    Alıcılar transaction sonuna kadar silinemez: hesabı aynı anda silinen takipçi beklenir ve atlanır.
    Commit etmez: yayımlamayla aynı transaction'dadır.
    """
    rows = (
        select(
            Follow.follower_id,
            literal(announcement.author_id),
            literal("announcement"),
            literal(announcement.id),
            literal(announcement.created_at, Notification.created_at.type),
            false(),
        )
        .join(User, User.id == Follow.follower_id)
        .where(
            Follow.followed_id == announcement.author_id,
            Follow.follower_id != announcement.author_id,
            User.notify_announcement.is_(True),
        )
        .with_for_update(read=True, key_share=True, of=User)
    )
    columns = ["recipient_id", "actor_id", "type", "announcement_id", "created_at", "read"]
    session.execute(insert(Notification).from_select(columns, rows))


def remove_announcement(session: Session, announcement_id: int) -> None:
    """Commit etmez."""
    session.execute(delete(Notification).where(Notification.announcement_id == announcement_id))


def remove_follow(session: Session, recipient_id: int, actor_id: int) -> None:
    """Commit etmez."""
    session.execute(
        delete(Notification).where(
            Notification.type == "follow",
            Notification.recipient_id == recipient_id,
            Notification.actor_id == actor_id,
        )
    )


def remove_pick(session: Session, comment_id: int) -> None:
    """Commit etmez."""
    session.execute(delete(Notification).where(Notification.type == "pick", Notification.comment_id == comment_id))


def remove_favorite(session: Session, actor_id: int, article_id: int) -> None:
    """Commit etmez."""
    session.execute(
        delete(Notification).where(
            Notification.type == "favorite",
            Notification.actor_id == actor_id,
            Notification.article_id == article_id,
        )
    )


def of_visible_article() -> ColumnElement[bool]:
    """Silinmiş makalenin bildirimi saklanır ama gösterilmez, sayılmaz ve okunmuş yapılmaz."""
    return ~Notification.article.has(Article.deleted_at.is_not(None))


def not_hidden_by_block() -> ColumnElement[bool]:
    """Yazarın engellediği alıcının duyuru bildirimi engel sürerken görünmez."""
    blocked = exists().where(Block.blocker_id == Notification.actor_id, Block.blocked_id == Notification.recipient_id)
    return ~and_(Notification.type == "announcement", blocked)


def visible() -> ColumnElement[bool]:
    """Alıcıya gösterilen, sayılan ve okunmuş yapılabilen bildirim."""
    return and_(of_visible_article(), not_hidden_by_block())


def find_by_recipient(session: Session, recipient_id: int, limit: int, offset: int) -> list[Notification]:
    """Kullanıcının bildirimlerinin en yeniden eskiye istenen dilimi."""
    query = (
        select(Notification)
        .where(Notification.recipient_id == recipient_id, visible())
        # Öneri aynı sorguda okunur: arada silinen öneri cevap bildirimini metinsiz bırakmaz.
        .options(
            selectinload(Notification.actor),
            selectinload(Notification.article),
            joinedload(Notification.suggestion),
            # Duyuru da aynı sorguda okunur: arada silinen duyuru bildirimini metinsiz bırakmaz.
            joinedload(Notification.announcement),
            joinedload(Notification.recommendation),
        )
        .order_by(Notification.created_at.desc(), Notification.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return list(session.scalars(query))


def counts(session: Session, recipient_id: int) -> tuple[int, int]:
    """`(toplam, okunmamış)`; tek sorgu."""
    query = select(func.count(), func.count().filter(Notification.read.is_(False))).where(
        Notification.recipient_id == recipient_id, visible()
    )
    total, unread = session.execute(query).one()
    return total, unread


def mark_all_read(session: Session, recipient_id: int) -> None:
    session.execute(
        update(Notification)
        .where(Notification.recipient_id == recipient_id, Notification.read.is_(False), visible())
        .values(read=True)
    )
    session.commit()
