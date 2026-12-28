from collections.abc import Iterable
from typing import Any

from sqlalchemy.orm import Session

from conduit.models.article import Article
from conduit.models.user import User
from conduit.repositories import reading_progress
from conduit.services.validation import validate_progress


def record(session: Session, user: User, article: Article, body: Any) -> None:
    """İlerleme yalnızca büyür; `0` için kayıt açılmaz."""
    progress = validate_progress(body)
    if progress > 0:
        reading_progress.raise_to(session, user.id, article.id, progress)


def progress_by_article(session: Session, viewer: User | None, article_ids: Iterable[int]) -> dict[int, int]:
    """`viewer`ın `article_ids` içindeki ilerlemeleri; kaydı olmayan makale yer almaz, oturum yoksa boş."""
    ids = set(article_ids)
    if viewer is None or not ids:
        return {}
    return reading_progress.progress_among(session, viewer.id, ids)
