from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from conduit.models.article_reaction import ArticleReaction


def save(session: Session, user_id: int, article_id: int, kind: str) -> None:
    """Kayıt yoksa ekler, varsa (aynı anda gelen istek dahil) türünü değiştirir. Commit etmez."""
    statement = insert(ArticleReaction).values(user_id=user_id, article_id=article_id, type=kind)
    session.execute(
        statement.on_conflict_do_update(
            index_elements=[ArticleReaction.user_id, ArticleReaction.article_id],
            set_={"type": statement.excluded.type},
        )
    )


def remove(session: Session, user_id: int, article_id: int) -> None:
    """Kayıt yoksa bir şey değişmez. Commit etmez."""
    session.execute(
        delete(ArticleReaction).where(ArticleReaction.user_id == user_id, ArticleReaction.article_id == article_id)
    )


def find(session: Session, article_id: int, viewer_id: int | None) -> tuple[dict[str, int], str | None]:
    """Verilmiş türlerin sayıları ve `viewer_id` kullanıcısının tepkisi.

    Tek sorgudur: sayılar ile kullanıcının tepkisi aynı andan okunur.
    """
    query = (
        select(
            ArticleReaction.type,
            func.count(),
            func.count().filter(ArticleReaction.user_id == viewer_id),
        )
        .where(ArticleReaction.article_id == article_id)
        .group_by(ArticleReaction.type)
    )
    rows = session.execute(query).all()
    counts = {kind: count for kind, count, _ in rows}
    return counts, next((kind for kind, _, own in rows if own), None)
