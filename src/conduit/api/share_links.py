from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Response, status
from sqlalchemy.orm import Session

from conduit.api.formats import timestamp
from conduit.core.database import get_session
from conduit.core.retry import RetryOnDeletedRoute
from conduit.models.article import Article
from conduit.services import articles, share_links, users

router = APIRouter(route_class=RetryOnDeletedRoute)


def _own_article(session: Session, authorization: str | None, slug: str) -> Article:
    # Sıra: kimlik, varlık, yazarlık.
    user = users.authenticate(session, authorization)
    return articles.get_own(session, user, slug)


def _share_link_response(token: str | None) -> dict[str, dict[str, str] | None]:
    return {"shareLink": None if token is None else {"token": token}}


@router.get("/articles/{slug}/share-link")
def read_share_link(
    slug: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, dict[str, str] | None]:
    article = _own_article(session, authorization, slug)
    return _share_link_response(share_links.get_token(session, article))


@router.post("/articles/{slug}/share-link")
def create_share_link(
    slug: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, dict[str, str] | None]:
    article = _own_article(session, authorization, slug)
    return _share_link_response(share_links.create(session, article))


@router.delete("/articles/{slug}/share-link", status_code=status.HTTP_204_NO_CONTENT)
def revoke_share_link(
    slug: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> Response:
    share_links.revoke(session, _own_article(session, authorization, slug))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# Oturum istemez; `Authorization` header'ı okunmaz. Okuma sayısı ve ilerleme yazılmaz.
@router.get("/draft-links/{token}")
def read_shared_article(
    token: str,
    response: Response,
    session: Annotated[Session, Depends(get_session)],
) -> dict[str, dict[str, Any]]:
    article = share_links.get_shared(session, token)
    # İptal edilebilen link: cevap dizine eklenmez ve saklanmaz.
    response.headers["X-Robots-Tag"] = "noindex"
    response.headers["Cache-Control"] = "no-store"
    return {
        "article": {
            "id": article.id,
            "slug": article.slug,
            "title": article.title,
            "description": article.description,
            "body": article.body,
            "contentWarning": article.content_warning,
            "sources": article.sources,
            "tagList": article.tag_list,
            "draft": article.draft,
            "createdAt": timestamp(article.created_at),
            "updatedAt": timestamp(article.updated_at),
            "author": {"username": article.author.username, "image": article.author.image},
        }
    }
