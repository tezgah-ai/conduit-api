from collections.abc import Iterable

from sqlalchemy.orm import Session

from conduit.models.article import Article
from conduit.models.user import User
from conduit.repositories import read_later


def save(session: Session, user: User, article: Article) -> None:
    """Tekrarlanabilir; yazara bildirim gitmez."""
    read_later.add(session, user.id, article.id)


def remove(session: Session, user: User, article: Article) -> None:
    """Tekrarlanabilir; kayıt yoksa bir şey değişmez."""
    read_later.remove(session, user.id, article.id)


def saved_ids(session: Session, viewer: User | None, article_ids: Iterable[int]) -> set[int]:
    """`article_ids` içinden `viewer`ın okuma listesindekiler; oturum yoksa (`None`) boş."""
    ids = set(article_ids)
    if viewer is None or not ids:
        return set()
    return read_later.saved_among(session, viewer.id, ids)
