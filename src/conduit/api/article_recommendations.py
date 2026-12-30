from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, Header, status
from sqlalchemy.orm import Session

from conduit.api.formats import timestamp
from conduit.core.database import get_session
from conduit.core.retry import RetryOnDeletedRoute
from conduit.services import article_recommendations, articles, users

router = APIRouter(route_class=RetryOnDeletedRoute)


@router.post("/articles/{slug}/recommendations", status_code=status.HTTP_201_CREATED)
def create_recommendation(
    slug: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
    body: Annotated[Any, Body()] = None,
) -> dict[str, dict[str, Any]]:
    # Sıra: kimlik, makale, alanlar, takipçi, bir kez kuralı, günlük sınır.
    user = users.authenticate(session, authorization)
    article = articles.get_published(session, slug)
    recommendation, recipient = article_recommendations.send(session, article, user, body)
    return {
        "recommendation": {
            "recipient": recipient,
            "note": recommendation.note,
            "createdAt": timestamp(recommendation.created_at),
        }
    }


@router.get("/articles/{slug}/recommendations")
def list_recipients(
    slug: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, list[dict[str, Any]]]:
    user = users.authenticate(session, authorization)
    article = articles.get_published(session, slug)
    found = article_recommendations.followers(session, article, user)
    return {
        "followers": [
            {"username": row.username, "image": row.image, "recommended": row.recommended} for row in found
        ]
    }
