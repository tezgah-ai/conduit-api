from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from conduit.models.article_note import ArticleNote


def find_body(session: Session, user_id: int, article_id: int) -> str | None:
    query = select(ArticleNote.body).where(ArticleNote.user_id == user_id, ArticleNote.article_id == article_id)
    return session.scalars(query).one_or_none()


def save(session: Session, user_id: int, article_id: int, body: str) -> None:
    """Notu yazar ya da değiştirir. Tek sorgudur: aynı anda gelen isteklerde de tek not kalır."""
    query = insert(ArticleNote).values(user_id=user_id, article_id=article_id, body=body)
    query = query.on_conflict_do_update(
        index_elements=[ArticleNote.user_id, ArticleNote.article_id], set_={"body": query.excluded.body}
    )
    session.execute(query)
    session.commit()


def remove(session: Session, user_id: int, article_id: int) -> None:
    """Not yoksa bir şey yapmaz."""
    session.execute(delete(ArticleNote).where(ArticleNote.user_id == user_id, ArticleNote.article_id == article_id))
    session.commit()
