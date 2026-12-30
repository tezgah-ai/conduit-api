"""Makale tepkisi adresleri."""
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, Header
from sqlalchemy.orm import Session

from conduit.core.database import get_session
from conduit.core.retry import RetryOnDeletedRoute
from conduit.services import article_reactions, articles, users

router = APIRouter(route_class=RetryOnDeletedRoute)


def _reactions_response(reactions: article_reactions.Reactions) -> dict[str, Any]:
    return {"reactions": {"counts": reactions.counts, "mine": reactions.mine}}


# Oturum istemez.
@router.get("/articles/{slug}/reactions")
def read_reactions(
    slug: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, Any]:
    viewer = users.identify(session, authorization)
    return _reactions_response(article_reactions.view(session, articles.get_published(session, slug), viewer))


@router.put("/articles/{slug}/reactions")
def save_reaction(
    slug: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
    body: Annotated[Any, Body()] = None,
) -> dict[str, Any]:
    # Sıra: kimlik, yayımlanmış makale, yazarlık, engel, `type`.
    user = users.authenticate(session, authorization)
    article = articles.get_published(session, slug)
    return _reactions_response(article_reactions.save(session, article, user, body))


@router.delete("/articles/{slug}/reactions")
def remove_reaction(
    slug: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, Any]:
    user = users.authenticate(session, authorization)
    article = articles.get_published(session, slug)
    return _reactions_response(article_reactions.remove(session, article, user))
