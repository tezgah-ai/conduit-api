from sqlalchemy import select
from sqlalchemy.orm import Session

from conduit.models.article import Article


def get_by_slug(session: Session, slug: str) -> Article | None:
    return session.scalars(select(Article).where(Article.slug == slug)).one_or_none()


def add(session: Session, article: Article) -> None:
    session.add(article)
    session.commit()


def save(session: Session) -> None:
    """Session'daki makale değişikliklerini kalıcı yapar."""
    session.commit()


def delete(session: Session, article: Article) -> None:
    session.delete(article)
    session.commit()
