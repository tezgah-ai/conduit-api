from collections.abc import Iterable

from sqlalchemy.orm import Session

from conduit.models.article import Article
from conduit.models.user import User
from conduit.repositories import favorites
from conduit.services import notifications


def favorite(session: Session, user: User, article: Article) -> None:
    """Tekrarlanabilir; yazar kendi makalesini de favorileyebilir."""
    if favorites.add(session, user.id, article.id):
        notifications.favorited(session, user, article)
    favorites.save(session)


def unfavorite(session: Session, user: User, article: Article) -> None:
    """Tekrarlanabilir; favori yoksa bir şey değişmez."""
    favorites.remove(session, user.id, article.id)
    notifications.unfavorited(session, user, article)
    favorites.save(session)


def counts(session: Session, article_ids: Iterable[int]) -> dict[int, int]:
    """Makale başına favorileyen kullanıcı sayısı; hiç favorilenmemiş makale sözlükte yer almaz."""
    ids = set(article_ids)
    if not ids:
        return {}
    return favorites.counts_by_article(session, ids)


def favorited_ids(session: Session, viewer: User | None, article_ids: Iterable[int]) -> set[int]:
    """`article_ids` içinden `viewer`ın favoriledikleri; oturum yoksa (`None`) boş."""
    ids = set(article_ids)
    if viewer is None or not ids:
        return set()
    return favorites.favorited_among(session, viewer.id, ids)
