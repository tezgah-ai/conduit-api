from sqlalchemy import and_, delete, exists, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, aliased

from conduit.models.block import Block
from conduit.models.follow import Follow
from conduit.models.user import User


def add(session: Session, follower_id: int, followed_id: int) -> bool:
    """Yeni kayıt eklendiyse `True`; kayıt zaten varsa (aynı anda gelen istek dahil) bir şey değişmez.

    Commit etmez: bildirim aynı transaction'da yazılır.
    """
    query = insert(Follow).values(follower_id=follower_id, followed_id=followed_id).on_conflict_do_nothing()
    return session.execute(query.returning(Follow.follower_id)).first() is not None


def remove(session: Session, follower_id: int, followed_id: int) -> None:
    """Commit etmez: bildirim aynı transaction'da silinir."""
    session.execute(delete(Follow).where(Follow.follower_id == follower_id, Follow.followed_id == followed_id))


def save(session: Session) -> None:
    session.commit()


def count_followers(session: Session, followed_id: int) -> int:
    query = select(func.count()).select_from(Follow).where(Follow.followed_id == followed_id)
    return session.scalars(query).one()


def followed_among(session: Session, follower_id: int, user_ids: set[int]) -> set[int]:
    """`user_ids` içinden `follower_id` kullanıcısının takip ettikleri; tek sorgu."""
    query = select(Follow.followed_id).where(Follow.follower_id == follower_id, Follow.followed_id.in_(user_ids))
    return set(session.scalars(query))


def common_followers(session: Session, viewer_id: int, followed_id: int, limit: int) -> tuple[int, list[str]]:
    """`viewer_id` kullanıcısının takip ettiklerinden `followed_id` kullanıcısını takip edenler.

    Toplam sayı ve küçük harfe göre alfabetik ilk `limit` username; tek sorgu. Bu iki kullanıcıdan biriyle
    arasında herhangi bir yönde engel olan sayılmaz; ikisinin arasında engel varsa sonuç boştur.
    """

    def blocked_between(first, second):
        return exists().where(
            or_(
                and_(Block.blocker_id == first, Block.blocked_id == second),
                and_(Block.blocker_id == second, Block.blocked_id == first),
            )
        )

    followee = aliased(Follow)
    query = (
        # Window function `LIMIT`ten önce hesaplanır: sayı bütün eşleşenlerindir.
        select(User.username, func.count().over())
        .join(followee, and_(followee.followed_id == User.id, followee.follower_id == viewer_id))
        .join(Follow, and_(Follow.follower_id == User.id, Follow.followed_id == followed_id))
        .where(
            ~blocked_between(viewer_id, User.id),
            ~blocked_between(followed_id, User.id),
            ~blocked_between(viewer_id, followed_id),
        )
        .order_by(func.lower(User.username))
        .limit(limit)
    )
    rows = session.execute(query).all()
    return (rows[0][1] if rows else 0), [row[0] for row in rows]
