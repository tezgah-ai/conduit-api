"""Anket adresleri."""
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, Header, Response, status
from sqlalchemy.orm import Session

from conduit.core.database import get_session
from conduit.core.retry import RetryOnDeletedRoute
from conduit.services import articles, polls, users

router = APIRouter(route_class=RetryOnDeletedRoute)


def _poll_response(poll: polls.PollView | None) -> dict[str, Any]:
    if poll is None:
        return {"poll": None}
    return {
        "poll": {
            "question": poll.question,
            "options": [{"id": o.id, "text": o.text, "percent": o.percent} for o in poll.options],
            "totalVotes": poll.total_votes,
            "votedOptionId": poll.voted_option_id,
        }
    }


# Oturum istemez; taslağın anketi yalnızca yazarına görünür.
@router.get("/articles/{slug}/poll")
def read_poll(
    slug: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, Any]:
    viewer = users.identify(session, authorization)
    return _poll_response(polls.view(session, articles.get(session, slug, viewer), viewer))


@router.put("/articles/{slug}/poll")
def save_poll(
    slug: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
    body: Annotated[Any, Body()] = None,
) -> dict[str, Any]:
    # Sıra: kimlik, varlık, yazarlık, oy, alanlar.
    user = users.authenticate(session, authorization)
    return _poll_response(polls.save(session, articles.get_own(session, user, slug), user, body))


@router.delete("/articles/{slug}/poll", status_code=status.HTTP_204_NO_CONTENT)
def remove_poll(
    slug: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> Response:
    user = users.authenticate(session, authorization)
    polls.remove(session, articles.get_own(session, user, slug))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/articles/{slug}/poll/vote")
def vote_in_poll(
    slug: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
    body: Annotated[Any, Body()] = None,
) -> dict[str, Any]:
    # Sıra: kimlik, yayımlanmış makale, anket, `optionId`.
    user = users.authenticate(session, authorization)
    return _poll_response(polls.vote(session, articles.get_published(session, slug), user, body))
