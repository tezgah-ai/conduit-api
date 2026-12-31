"""Yazara sorular."""
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from conduit.core.errors import ApiError
from conduit.models.question import Question
from conduit.models.user import User
from conduit.repositories import blocks, questions, users
from conduit.services import notifications
from conduit.services.users import get_by_username
from conduit.services.validation import (
    parse_id,
    validate_pagination,
    validate_question_answer,
    validate_question_author,
    validate_question_body,
)


def _refused(status_code: int, message: str) -> ApiError:
    return ApiError(status_code, {"question": [message]})


def _not_found() -> ApiError:
    return _refused(404, "not found")


def ask(session: Session, asker: User, body: Any) -> Question:
    """Soruyu ve yazarın bildirimini tek transaction'da yazar.

    Dönen nesne session'a bağlı değildir: commit sonrası yeniden okuma başarısız olup istek ikinci kez yazmaz.
    """
    author = get_by_username(session, validate_question_author(body))
    asker_id, author_id = asker.id, author.id
    if asker_id == author_id:
        raise _refused(422, "cannot ask yourself")
    if blocks.exists_between(session, asker_id, author_id):
        raise _refused(403, "blocked")
    if not author.accepts_questions:
        raise _refused(403, "not accepted")
    text = validate_question_body(body)
    # Aynı soranın eşzamanlı istekleri sıraya girer: ikincisi ilkinin sorusunu görür.
    if not users.lock(session, asker_id):
        raise ApiError(401, {"token": ["is invalid"]})
    if questions.has_pending(session, asker_id, author_id):
        raise _refused(422, "already pending")
    question = Question(asker_id=asker_id, author_id=author_id, body=text)
    questions.add(session, question)
    notifications.asked(session, question)
    session.expunge(question)
    session.commit()
    return question


def _lock_received(session: Session, author: User, question_id: str) -> Question:
    """`author`a sorulmuş soruyu kilitler; yoksa ya da başkasına sorulmuşsa 404.

    Kilit sırası hesap silmedekiyle aynıdır: önce kullanıcılar, sonra soru. Ters sırada iki transaction
    birbirini bekler (deadlock).
    """
    author_id = author.id
    number = parse_id(question_id)
    asker_id = None if number is None else questions.asker_of(session, number, author_id)
    if asker_id is None:
        raise _not_found()
    if not users.lock_reference(session, author_id):
        raise ApiError(401, {"token": ["is invalid"]})
    if not users.lock_reference(session, asker_id):
        raise _not_found()
    question = questions.lock(session, number)
    if question is None:
        raise _not_found()
    return question


def answer(session: Session, author: User, question_id: str, body: Any) -> Question:
    """Cevabı ve soranın bildirimini tek transaction'da yazar; soru bir kez cevaplanır.

    Dönen nesne ve soranı session'a bağlı değildir: commit sonrası yeniden okuma yapılmaz.
    """
    question = _lock_received(session, author, question_id)
    if question.answered_at is not None:
        raise _refused(422, "already answered")
    question.answer = validate_question_answer(body)
    question.answered_at = datetime.now(UTC)
    notifications.answered(session, question)
    session.flush()
    session.expunge(question.asker)
    session.expunge(question)
    session.commit()
    return question


def delete(session: Session, author: User, question_id: str) -> None:
    question = _lock_received(session, author, question_id)
    questions.remove(session, question.id)
    session.commit()


def pending(session: Session, author: User, limit: str | None, offset: str | None) -> tuple[list[Question], int]:
    """Yazarın cevaplanmamış sorularının istenen sayfası ve toplam sayı."""
    page_limit, page_offset = validate_pagination(limit, offset)
    return questions.pending(session, author.id, page_limit, page_offset)


def answered(session: Session, username: str, limit: str | None, offset: str | None) -> tuple[list[Question], int]:
    """Yazarın cevaplanmış sorularının istenen sayfası ve toplam sayı; yazar yoksa 404."""
    author = get_by_username(session, username)
    page_limit, page_offset = validate_pagination(limit, offset)
    return questions.answered(session, author.id, page_limit, page_offset)
