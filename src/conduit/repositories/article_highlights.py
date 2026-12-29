from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from conduit.models.article_highlight import ArticleHighlight


def find_all(session: Session, user_id: int, article_id: int) -> list[ArticleHighlight]:
    """Saklanma sırasıyla."""
    query = (
        select(ArticleHighlight)
        .where(ArticleHighlight.user_id == user_id, ArticleHighlight.article_id == article_id)
        .order_by(ArticleHighlight.id)
    )
    return list(session.scalars(query))


def find_same(session: Session, user_id: int, article_id: int, text: str, occurrence: int) -> ArticleHighlight | None:
    query = select(ArticleHighlight).where(
        ArticleHighlight.user_id == user_id,
        ArticleHighlight.article_id == article_id,
        ArticleHighlight.text == text,
        ArticleHighlight.occurrence == occurrence,
    )
    return session.scalars(query).one_or_none()


def count(session: Session, user_id: int, article_id: int) -> int:
    query = (
        select(func.count())
        .select_from(ArticleHighlight)
        .where(ArticleHighlight.user_id == user_id, ArticleHighlight.article_id == article_id)
    )
    return session.scalar(query)


def add(session: Session, highlight: ArticleHighlight) -> None:
    """Commit sonrası nesne yeniden okunmaz: okuma başarısız olursa istek baştan çalışıp ikinci kez yazardı."""
    session.add(highlight)
    session.expire_on_commit = False
    session.commit()


def remove(session: Session, user_id: int, article_id: int, highlight_id: int) -> None:
    """Kullanıcının bu makalede böyle bir cümlesi yoksa bir şey yapmaz."""
    session.execute(
        delete(ArticleHighlight).where(
            ArticleHighlight.id == highlight_id,
            ArticleHighlight.user_id == user_id,
            ArticleHighlight.article_id == article_id,
        )
    )
    session.commit()
