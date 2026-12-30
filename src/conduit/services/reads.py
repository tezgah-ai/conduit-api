from typing import Any

from sqlalchemy.orm import Session

from conduit.models.article import Article
from conduit.models.user import User
from conduit.repositories import reading_history, reads
from conduit.services.validation import validate_reader_id


def record(session: Session, article: Article, user: User | None, body: Any) -> None:
    """Okuyucuyu makalede bir kez sayar; yazarın okuması sayılmaz.

    Okuyucu, oturum varsa `user`, yoksa gövdedeki `readerId` değeridir.
    Geçmişi açık olan kullanıcının okuması okuma geçmişine de yazılır.
    """
    if user is None:
        reads.add(session, article.id, None, validate_reader_id(body))
    elif user.id != article.author_id:
        # `reads.add` commit eder; değerler nesneler yeniden yüklenmesin diye önceden alınır.
        article_id, user_id, keep = article.id, user.id, user.keep_reading_history
        reads.add(session, article_id, user_id, None)
        if keep:
            reading_history.save(session, user_id, article_id)


def count(session: Session, article: Article) -> int:
    """Makalenin farklı okuyucu sayısı."""
    return reads.count(session, article.id)
