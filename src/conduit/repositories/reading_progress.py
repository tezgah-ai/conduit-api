from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from conduit.models.reading_progress import ReadingProgress


def raise_to(session: Session, user_id: int, article_id: int, progress: int) -> None:
    """Saklanan değeri `progress`e yükseltir; kayıtlı değer daha büyükse değişmez.

    Tek sorgudur: aynı anda gelen isteklerde de büyük değer kalır.
    """
    query = insert(ReadingProgress).values(user_id=user_id, article_id=article_id, progress=progress)
    query = query.on_conflict_do_update(
        index_elements=[ReadingProgress.user_id, ReadingProgress.article_id],
        set_={"progress": query.excluded.progress},
        where=ReadingProgress.progress < query.excluded.progress,
    )
    session.execute(query)
    session.commit()


def progress_among(session: Session, user_id: int, article_ids: set[int]) -> dict[int, int]:
    """`article_ids` içinden `user_id` kullanıcısının ilerlemesi olanların `article_id` -> yüzde eşlemesi; tek sorgu."""
    query = select(ReadingProgress.article_id, ReadingProgress.progress).where(
        ReadingProgress.user_id == user_id, ReadingProgress.article_id.in_(article_ids)
    )
    return {article_id: progress for article_id, progress in session.execute(query)}
