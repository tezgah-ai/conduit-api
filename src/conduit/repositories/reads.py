from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from conduit.models.read import ArticleRead


def add(session: Session, article_id: int, user_id: int | None, reader_id: str | None) -> None:
    """Okuyucu bu makalede zaten kayıtlıysa (aynı anda gelen istek dahil) bir şey değişmez."""
    query = insert(ArticleRead).values(article_id=article_id, user_id=user_id, reader_id=reader_id)
    session.execute(query.on_conflict_do_nothing())
    session.commit()


def count(session: Session, article_id: int) -> int:
    query = select(func.count()).select_from(ArticleRead).where(ArticleRead.article_id == article_id)
    return session.scalar(query)
