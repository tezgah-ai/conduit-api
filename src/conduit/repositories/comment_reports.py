from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from conduit.models.comment import Comment
from conduit.models.comment_report import CommentReport


def add(session: Session, user_id: int, comment_id: int, reason: str) -> bool:
    """Kullanıcının bu yorum için kaydı varsa (aynı anda gelen istek dahil) yazmaz ve `False` döner. Commit etmez."""
    statement = (
        insert(CommentReport)
        .values(user_id=user_id, comment_id=comment_id, reason=reason)
        .on_conflict_do_nothing()
        .returning(CommentReport.comment_id)
    )
    return session.scalar(statement) is not None


def close(session: Session, comment_id: int) -> None:
    """Yorumun açık şikâyetlerini kapatır. Commit etmez."""
    session.execute(
        update(CommentReport)
        .where(CommentReport.comment_id == comment_id, CommentReport.closed.is_(False))
        .values(closed=True)
    )


def open_counts(session: Session, article_id: int) -> list[tuple[int, str, int]]:
    """Makalenin yorumlarındaki açık şikâyetlerin `(comment_id, reason, sayı)` değerleri, `comment_id` sırasıyla."""
    query = (
        select(CommentReport.comment_id, CommentReport.reason, func.count())
        .join(Comment, Comment.id == CommentReport.comment_id)
        .where(Comment.article_id == article_id, CommentReport.closed.is_(False))
        .group_by(CommentReport.comment_id, CommentReport.reason)
        .order_by(CommentReport.comment_id, CommentReport.reason)
    )
    return [tuple(row) for row in session.execute(query)]


def reported_among(session: Session, user_id: int, comment_ids: set[int]) -> set[int]:
    """`comment_ids` içinden `user_id` kullanıcısının şikâyet ettiği (kapatılanlar dahil) yorumlar; tek sorgu."""
    query = select(CommentReport.comment_id).where(
        CommentReport.user_id == user_id, CommentReport.comment_id.in_(comment_ids)
    )
    return set(session.scalars(query))
