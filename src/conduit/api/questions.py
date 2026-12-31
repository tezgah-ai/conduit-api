"""Yazara soru adresleri."""
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, Header, Response, status
from sqlalchemy.orm import Session

from conduit.api.formats import timestamp
from conduit.core.database import get_session
from conduit.core.retry import RetryOnDeletedRoute
from conduit.models.question import Question
from conduit.services import questions, users

router = APIRouter(route_class=RetryOnDeletedRoute)


def _question(question: Question) -> dict[str, Any]:
    return {"id": question.id, "body": question.body, "createdAt": timestamp(question.created_at)}


def _listed(question: Question) -> dict[str, Any]:
    asker = question.asker
    return {**_question(question), "asker": {"username": asker.username, "image": asker.image}}


def _answered(question: Question) -> dict[str, Any]:
    return {**_listed(question), "answer": question.answer, "answeredAt": timestamp(question.answered_at)}


@router.post("/questions", status_code=status.HTTP_201_CREATED)
def ask_question(
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
    body: Annotated[Any, Body()] = None,
) -> dict[str, Any]:
    user = users.authenticate(session, authorization)
    return {"question": _question(questions.ask(session, user, body))}


@router.get("/questions/pending")
def list_pending_questions(
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
    # Metin olarak alınır: hatalı değer `{"errors": ...}` biçiminde 422 döner.
    limit: str | None = None,
    offset: str | None = None,
) -> dict[str, Any]:
    user = users.authenticate(session, authorization)
    found, total = questions.pending(session, user, limit, offset)
    return {"questions": [_listed(item) for item in found], "questionsCount": total}


# Oturum istemez.
@router.get("/questions")
def list_answered_questions(
    session: Annotated[Session, Depends(get_session)],
    author: str = "",
    limit: str | None = None,
    offset: str | None = None,
) -> dict[str, Any]:
    found, total = questions.answered(session, author, limit, offset)
    return {"questions": [_answered(item) for item in found], "questionsCount": total}


# `id` metin olarak alınır: sayı olmayan değer de `{"errors": ...}` biçiminde 404 döner.
@router.put("/questions/{question_id}")
def answer_question(
    question_id: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
    body: Annotated[Any, Body()] = None,
) -> Response:
    user = users.authenticate(session, authorization)
    questions.answer(session, user, question_id, body)
    return Response(status_code=status.HTTP_200_OK)


@router.delete("/questions/{question_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_question(
    question_id: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> Response:
    user = users.authenticate(session, authorization)
    questions.delete(session, user, question_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
