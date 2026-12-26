from sqlalchemy import or_, select
from sqlalchemy.orm import Session, selectinload

from conduit.models.comment import Comment


def get(session: Session, comment_id: int) -> Comment | None:
    return session.get(Comment, comment_id)


def find_by_article(
    session: Session, article_id: int, include_hidden: bool, owner_id: int | None
) -> list[Comment]:
    """Makalenin yorumları, en yeniden eskiye.

    `include_hidden` değilse gizli yorumlardan yalnızca `owner_id` kullanıcısınınkiler döner.
    """
    query = (
        select(Comment)
        .where(Comment.article_id == article_id)
        .options(selectinload(Comment.author))
        .order_by(Comment.created_at.desc(), Comment.id.desc())
    )
    if not include_hidden:
        visible = Comment.hidden.is_(False)
        if owner_id is not None:
            visible = or_(visible, Comment.author_id == owner_id)
        query = query.where(visible)
    return list(session.scalars(query))


def add(session: Session, comment: Comment) -> None:
    """Yorumun id'si atanır ama commit edilmez: bildirim aynı transaction'da yazılır."""
    session.add(comment)
    session.flush()


def save(session: Session) -> None:
    session.commit()


def delete(session: Session, comment: Comment) -> None:
    session.delete(comment)
    session.commit()
