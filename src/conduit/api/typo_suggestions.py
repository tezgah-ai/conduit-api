from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, Header, status
from sqlalchemy.orm import Session

from conduit.api.formats import timestamp
from conduit.core.database import get_session
from conduit.core.retry import RetryOnDeletedRoute
from conduit.models.typo_suggestion import TypoSuggestion
from conduit.services import articles, typo_suggestions, users

router = APIRouter(route_class=RetryOnDeletedRoute)


def _suggestion(suggestion: TypoSuggestion) -> dict[str, Any]:
    sender = suggestion.sender
    return {
        "id": suggestion.id,
        "original": suggestion.original,
        "correction": suggestion.correction,
        "status": suggestion.status,
        "createdAt": timestamp(suggestion.created_at),
        "sender": {"username": sender.username, "image": sender.image},
    }


@router.post("/articles/{slug}/suggestions", status_code=status.HTTP_201_CREATED)
def create_suggestion(
    slug: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
    body: Annotated[Any, Body()] = None,
) -> dict[str, dict[str, Any]]:
    # Sıra: kimlik, makale, yazarlık, engel, alanlar, tekrar.
    user = users.authenticate(session, authorization)
    article = articles.get_published(session, slug)
    return {"suggestion": _suggestion(typo_suggestions.create(session, article, user, body))}


@router.get("/articles/{slug}/suggestions")
def list_suggestions(
    slug: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, Any]:
    # Sıra: kimlik, makale, makale yazarlığı.
    user = users.authenticate(session, authorization)
    article = articles.get_published(session, slug)
    found = typo_suggestions.list_for(session, article, user)
    return {"suggestions": [_suggestion(item) for item in found], "suggestionsCount": len(found)}


@router.put("/articles/{slug}/suggestions/{suggestion_id}")
def answer_suggestion(
    slug: str,
    # Metin olarak alınır: sayı olmayan değer de `{"errors": ...}` biçiminde 404 döner.
    suggestion_id: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
    body: Annotated[Any, Body()] = None,
) -> dict[str, dict[str, Any]]:
    # Sıra: kimlik, makale, makale yazarlığı, öneri, cevap.
    user = users.authenticate(session, authorization)
    article = articles.get_published(session, slug)
    return {"suggestion": _suggestion(typo_suggestions.answer(session, article, user, suggestion_id, body))}
