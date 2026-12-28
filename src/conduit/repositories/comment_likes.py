from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from conduit.models.comment_like import CommentLike


def add(session: Session, user_id: int, comment_id: int) -> None:
    """Kayıt zaten varsa (aynı anda gelen istek dahil) bir şey değişmez. Commit etmez."""
    session.execute(insert(CommentLike).values(user_id=user_id, comment_id=comment_id).on_conflict_do_nothing())


def remove(session: Session, user_id: int, comment_id: int) -> None:
    """Kayıt yoksa bir şey değişmez. Commit etmez."""
    session.execute(delete(CommentLike).where(CommentLike.user_id == user_id, CommentLike.comment_id == comment_id))


def counts_by_comment(session: Session, comment_ids: set[int]) -> dict[int, int]:
    """`comment_ids` içinden beğenilmiş olanların beğeni sayıları; tek sorgu."""
    query = (
        select(CommentLike.comment_id, func.count())
        .where(CommentLike.comment_id.in_(comment_ids))
        .group_by(CommentLike.comment_id)
    )
    return {comment_id: count for comment_id, count in session.execute(query)}


def liked_among(session: Session, user_id: int, comment_ids: set[int]) -> set[int]:
    """`comment_ids` içinden `user_id` kullanıcısının beğendiği yorumlar; tek sorgu."""
    query = select(CommentLike.comment_id).where(
        CommentLike.user_id == user_id, CommentLike.comment_id.in_(comment_ids)
    )
    return set(session.scalars(query))
