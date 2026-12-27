from typing import Any

from sqlalchemy.orm import Session

from conduit.models.article import Article
from conduit.models.user import User
from conduit.repositories import reads
from conduit.services.validation import validate_reader_id


def record(session: Session, article: Article, user: User | None, body: Any) -> None:
    """Okuyucuyu makalede bir kez sayar; yazarın okuması sayılmaz.

    Okuyucu, oturum varsa `user`, yoksa gövdedeki `readerId` değeridir.
    """
    if user is None:
        reads.add(session, article.id, None, validate_reader_id(body))
    elif user.id != article.author_id:
        reads.add(session, article.id, user.id, None)


def count(session: Session, article: Article) -> int:
    """Makalenin farklı okuyucu sayısı."""
    return reads.count(session, article.id)
