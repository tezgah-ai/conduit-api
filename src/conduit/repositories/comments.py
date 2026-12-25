from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from conduit.models.comment import Comment


def get(session: Session, comment_id: int) -> Comment | None:
    return session.get(Comment, comment_id)


def find_by_article(session: Session, article_id: int) -> list[Comment]:
    """Makalenin yorumları, en yeniden eskiye."""
    query = (
        select(Comment)
        .where(Comment.article_id == article_id)
        .options(selectinload(Comment.author))
        .order_by(Comment.created_at.desc(), Comment.id.desc())
    )
    return list(session.scalars(query))


def add(session: Session, comment: Comment) -> None:
    session.add(comment)
    session.commit()


def delete(session: Session, comment: Comment) -> None:
    session.delete(comment)
    session.commit()
