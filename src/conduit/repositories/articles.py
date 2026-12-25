from sqlalchemy import ColumnElement, func, select
from sqlalchemy.orm import Session, selectinload

from conduit.models.article import Article
from conduit.models.favorite import Favorite
from conduit.models.follow import Follow
from conduit.models.user import User


def get_by_slug(session: Session, slug: str) -> Article | None:
    return session.scalars(select(Article).where(Article.slug == slug)).one_or_none()


def find(
    session: Session, tag: str | None, author: str | None, favorited: str | None, limit: int, offset: int
) -> tuple[list[Article], int]:
    """Süzgece uyan makalelerin en yeniden eskiye istenen dilimi ve süzgece uyan toplam sayı."""
    conditions = []
    if tag is not None:
        conditions.append(Article.tag_list.contains([tag]))
    if author is not None:
        conditions.append(Article.author.has(User.username == author))
    if favorited is not None:
        by_user = select(Favorite.article_id).join(User, User.id == Favorite.user_id).where(User.username == favorited)
        conditions.append(Article.id.in_(by_user))
    return _page(session, conditions, limit, offset)


def find_by_followed(session: Session, follower_id: int, limit: int, offset: int) -> tuple[list[Article], int]:
    """`follower_id` kullanıcısının takip ettiği yazarların makaleleri; dilim ve toplam `find` gibidir."""
    followed = select(Follow.followed_id).where(Follow.follower_id == follower_id)
    return _page(session, [Article.author_id.in_(followed)], limit, offset)


def _page(
    session: Session, conditions: list[ColumnElement[bool]], limit: int, offset: int
) -> tuple[list[Article], int]:
    total =session.scalars(select(func.count()).select_from(Article).where(*conditions)).one()
    query = (
        select(Article)
        .where(*conditions)
        .options(selectinload(Article.author))
        # Aynı anda oluşanlarda `id` sırayı sabit tutar; yoksa sayfalar arasında makale tekrar edebilir.
        .order_by(Article.created_at.desc(), Article.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return list(session.scalars(query)), total


def tags_by_usage(session: Session) -> list[str]:
    """Kullanılan etiketler: kullanan makale sayısına göre çoktan aza, eşitlikte alfabetik."""
    # Makalenin dizisinde etiket tekrar etmez; satır sayısı makale sayısıdır.
    used = select(func.unnest(Article.tag_list).label("tag")).subquery()
    query = select(used.c.tag).group_by(used.c.tag).order_by(func.count().desc(), used.c.tag)
    return list(session.scalars(query))


def add(session: Session, article: Article) -> None:
    session.add(article)
    session.commit()


def save(session: Session) -> None:
    """Session'daki makale değişikliklerini kalıcı yapar."""
    session.commit()


def delete(session: Session, article: Article) -> None:
    session.delete(article)
    session.commit()
