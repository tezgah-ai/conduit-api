from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, joinedload

from conduit.models.article import Article
from conduit.models.share_link import ShareLink
from conduit.repositories import articles


def get_token(session: Session, article_id: int) -> str | None:
    return session.scalars(select(ShareLink.token).where(ShareLink.article_id == article_id)).one_or_none()


def add(session: Session, article_id: int, token: str) -> str | None:
    """Makalenin linki yoksa `token` ile oluşturur; kalıcı olan token'ı döner.

    Link varsa (aynı anda gelen istek dahil) o korunur. Araya giren bir iptal onu sildiyse `None`.
    """
    query = insert(ShareLink).values(article_id=article_id, token=token)
    session.execute(query.on_conflict_do_nothing(index_elements=[ShareLink.article_id]))
    kept = get_token(session, article_id)
    session.commit()
    return kept


def remove(session: Session, article_id: int) -> None:
    """Link yoksa bir şey değişmez."""
    session.execute(delete(ShareLink).where(ShareLink.article_id == article_id))
    session.commit()


def find_article(session: Session, token: str) -> Article | None:
    """Linki `token` olan silinmemiş makale; zamanı gelen taslaklar önce yayımlanır."""
    articles.publish_due(session)
    # Yazar aynı ifadede okunur; araya giren bir silme makaleyi yazarsız bırakamaz.
    query = (
        select(Article)
        .join(ShareLink, ShareLink.article_id == Article.id)
        .where(ShareLink.token == token, Article.deleted_at.is_(None))
        .options(joinedload(Article.author))
    )
    return session.scalars(query).one_or_none()
