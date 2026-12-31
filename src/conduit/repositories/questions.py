from sqlalchemy import ColumnElement, Row, delete, exists, func, select
from sqlalchemy.orm import Session, aliased, joinedload

from conduit.models.question import Question
from conduit.models.user import User


def add(session: Session, question: Question) -> None:
    """Commit etmez: bildirim aynı transaction'da yazılır."""
    session.add(question)
    session.flush()


def has_pending(session: Session, asker_id: int, author_id: int) -> bool:
    query = select(
        exists().where(
            Question.asker_id == asker_id, Question.author_id == author_id, Question.answered_at.is_(None)
        )
    )
    return session.scalars(query).one()


def asker_of(session: Session, question_id: int, author_id: int) -> int | None:
    """`author_id` yazarına sorulmuş sorunun soranı; böyle bir soru yoksa `None`. Kilitlemez."""
    query = select(Question.asker_id).where(Question.id == question_id, Question.author_id == author_id)
    return session.scalars(query).one_or_none()


def lock(session: Session, question_id: int) -> Question | None:
    """Soruyu transaction sonuna kadar kilitler; silinmişse `None`."""
    query = select(Question).where(Question.id == question_id).with_for_update()
    return session.scalars(query).one_or_none()


def remove(session: Session, question_id: int) -> None:
    """Bildirimlerini veritabanı siler. Commit etmez."""
    session.execute(delete(Question).where(Question.id == question_id))


def _page(
    session: Session, condition: list[ColumnElement[bool]], newest: ColumnElement, limit: int, offset: int
) -> tuple[list[Question], int]:
    query = (
        select(Question)
        .where(*condition)
        # Soran aynı sorguda okunur: arada silinen hesap soruyu sahipsiz bırakmaz.
        .options(joinedload(Question.asker, innerjoin=True))
        .order_by(newest.desc(), Question.id.desc())
        .limit(limit)
        .offset(offset)
    )
    total = session.scalars(select(func.count()).select_from(Question).where(*condition)).one()
    return list(session.scalars(query)), total


def pending(session: Session, author_id: int, limit: int, offset: int) -> tuple[list[Question], int]:
    """Cevaplanmamış soruların en yeniden eskiye istenen dilimi ve toplam sayı."""
    condition = [Question.author_id == author_id, Question.answered_at.is_(None)]
    return _page(session, condition, Question.created_at, limit, offset)


def answered(session: Session, author_id: int, limit: int, offset: int) -> tuple[list[Question], int]:
    """Cevaplanmış soruların son cevaplanandan başlayan istenen dilimi ve toplam sayı."""
    condition = [Question.author_id == author_id, Question.answered_at.is_not(None)]
    return _page(session, condition, Question.answered_at, limit, offset)


def _with_username(session: Session, own: ColumnElement, other: ColumnElement, user_id: int) -> list[Row]:
    """`(karşı tarafın adı, soru)` satırları, eskiden yeniye."""
    counterpart = aliased(User)
    query = (
        select(counterpart.username, Question)
        .join(counterpart, counterpart.id == other)
        .where(own == user_id)
        .order_by(Question.created_at, Question.id)
    )
    return list(session.execute(query))


def asked_by(session: Session, user_id: int) -> list[Row[tuple[str, Question]]]:
    """Kullanıcının sorduğu sorular ve yazarların adı."""
    return _with_username(session, Question.asker_id, Question.author_id, user_id)


def received_by(session: Session, user_id: int) -> list[Row[tuple[str, Question]]]:
    """Kullanıcıya sorulan sorular ve soranların adı."""
    return _with_username(session, Question.author_id, Question.asker_id, user_id)
