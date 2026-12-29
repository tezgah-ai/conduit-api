from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, joinedload

from conduit.models.typo_suggestion import TypoSuggestion


def add(session: Session, article_id: int, sender_id: int, original: str, correction: str) -> TypoSuggestion | None:
    """Aynı öneri zaten varsa (aynı anda gelen istek dahil) `None`. Commit etmez."""
    query = insert(TypoSuggestion).values(
        article_id=article_id, sender_id=sender_id, original=original, correction=correction
    )
    return session.scalars(query.on_conflict_do_nothing().returning(TypoSuggestion)).one_or_none()


def get(session: Session, suggestion_id: int) -> TypoSuggestion | None:
    """Öneri ve göndereni; tek sorgu."""
    return session.get(TypoSuggestion, suggestion_id, options=[joinedload(TypoSuggestion.sender, innerjoin=True)])


def find_by_article(session: Session, article_id: int) -> list[TypoSuggestion]:
    """Makalenin önerileri ve gönderenleri, en yeniden eskiye; tek sorgu."""
    query = (
        select(TypoSuggestion)
        .where(TypoSuggestion.article_id == article_id)
        .options(joinedload(TypoSuggestion.sender, innerjoin=True))
        .order_by(TypoSuggestion.created_at.desc(), TypoSuggestion.id.desc())
    )
    return list(session.scalars(query))


def answer(session: Session, suggestion_id: int, status: str) -> bool:
    """Bekleyen öneriye cevabı yazar; öneri bekleyen değilse `False`. Commit etmez.

    Tek ifadedir: aynı anda gelen cevaplardan yalnızca biri satırı günceller.
    """
    query = (
        update(TypoSuggestion)
        .where(TypoSuggestion.id == suggestion_id, TypoSuggestion.status == "pending")
        .values(status=status)
        .returning(TypoSuggestion.id)
        .execution_options(synchronize_session=False)
    )
    return session.execute(query).first() is not None


def status_of(session: Session, suggestion_id: int) -> str | None:
    """Veritabanındaki güncel durum; öneri silinmişse `None`."""
    return session.scalars(select(TypoSuggestion.status).where(TypoSuggestion.id == suggestion_id)).one_or_none()
