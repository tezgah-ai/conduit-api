from sqlalchemy import select
from sqlalchemy.orm import Session

from conduit.models.article import Article
from conduit.models.article_version import ArticleVersion


def add(session: Session, version: ArticleVersion) -> None:
    """Commit etmez: sürüm, makaledeki değişiklikle aynı transaction'da kalıcı olur."""
    session.add(version)


def find(session: Session, article_id: int) -> list[ArticleVersion]:
    """Makalenin sürümleri, en yeni önce."""
    query = select(ArticleVersion).where(ArticleVersion.article_id == article_id).order_by(ArticleVersion.id.desc())
    return list(session.scalars(query))


def get(session: Session, article_id: int, version_id: int) -> ArticleVersion | None:
    """`article_id` makalesinin `version_id` sürümü; böyle bir sürümü yoksa `None`."""
    query = select(ArticleVersion).where(ArticleVersion.article_id == article_id, ArticleVersion.id == version_id)
    return session.scalars(query).one_or_none()


def find_by_author(session: Session, author_id: int) -> list[ArticleVersion]:
    """Yazarın silinmemiş makalelerinin sürümleri, en yeni önce."""
    query = (
        select(ArticleVersion)
        .join(Article, Article.id == ArticleVersion.article_id)
        .where(Article.author_id == author_id, Article.deleted_at.is_(None))
        .order_by(ArticleVersion.id.desc())
    )
    return list(session.scalars(query))
