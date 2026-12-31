from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session, selectinload

from conduit.models.comment import Comment


def get(session: Session, comment_id: int) -> Comment | None:
    return session.get(Comment, comment_id)


def lock(session: Session, comment_id: int) -> Comment | None:
    """Satırı transaction sonuna kadar kilitleyip güncel halini okur; yorum silinmişse `None`."""
    # `populate_existing`: yorum session'a zaten yüklüdür; alanları kilitli satırdan yenilenir.
    return session.get(Comment, comment_id, with_for_update=True, populate_existing=True)


def unpick_all(session: Session, article_id: int) -> list[int]:
    """Makalenin seçimini kaldırır ve seçili olan yorumun id'sini döner. Commit etmez."""
    query = (
        update(Comment)
        .where(Comment.article_id == article_id, Comment.picked.is_(True))
        .values(picked=False)
        .returning(Comment.id)
    )
    return list(session.scalars(query))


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


def save_and_keep_loaded(session: Session) -> None:
    """Commit sonrası nesneler yeniden okunmaz: o arada silinen yorum da cevapta döner."""
    session.expire_on_commit = False
    session.commit()


def delete(session: Session, comment: Comment) -> None:
    session.delete(comment)
    session.commit()
