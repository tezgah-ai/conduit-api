from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, Header, Response, status
from sqlalchemy.orm import Session

from conduit.core.database import get_session
from conduit.models.article import Article
from conduit.services import articles, users

router = APIRouter()


def _timestamp(value: datetime) -> str:
    """ISO 8601, UTC (`...Z`)."""
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _article_summary(article: Article) -> dict[str, Any]:
    """Makalenin `body` dışındaki alanları (listedeki biçim)."""
    author = article.author
    return {
        "slug": article.slug,
        "title": article.title,
        "description": article.description,
        "tagList": article.tag_list,
        "createdAt": _timestamp(article.created_at),
        "updatedAt": _timestamp(article.updated_at),
        # Favorileme ve takip henüz yok.
        "favorited": False,
        "favoritesCount": 0,
        "author": {"username": author.username, "bio": author.bio, "image": author.image, "following": False},
    }


def _article_response(article: Article) -> dict[str, dict[str, Any]]:
    return {"article": {**_article_summary(article), "body": article.body}}


# Oturum istemez; `Authorization` header'ı okunmaz.
@router.get("/articles")
def list_articles(
    session: Annotated[Session, Depends(get_session)],
    tag: str | None = None,
    author: str | None = None,
    # Metin olarak alınır: hatalı değer `{"errors": ...}` biçiminde 422 döner.
    limit: str | None = None,
    offset: str | None = None,
) -> dict[str, Any]:
    found, total = articles.search(session, tag, author, limit, offset)
    return {"articles": [_article_summary(article) for article in found], "articlesCount": total}


@router.post("/articles", status_code=status.HTTP_201_CREATED)
def create_article(
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
    body: Annotated[Any, Body()] = None,
) -> dict[str, dict[str, Any]]:
    # Kimlik kontrolü alan doğrulamasından önce yapılır.
    user = users.authenticate(session, authorization)
    return _article_response(articles.create(session, user, body))


# Oturum istemez; `Authorization` header'ı okunmaz.
@router.get("/articles/{slug}")
def read_article(slug: str, session: Annotated[Session, Depends(get_session)]) -> dict[str, dict[str, Any]]:
    return _article_response(articles.get(session, slug))


@router.put("/articles/{slug}")
def update_article(
    slug: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
    body: Annotated[Any, Body()] = None,
) -> dict[str, dict[str, Any]]:
    # Sıra: kimlik, varlık, yazarlık, alanlar.
    user = users.authenticate(session, authorization)
    article = articles.get_own(session, user, slug)
    return _article_response(articles.update(session, article, body))


@router.delete("/articles/{slug}", status_code=status.HTTP_204_NO_CONTENT)
def delete_article(
    slug: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> Response:
    user = users.authenticate(session, authorization)
    articles.delete(session, articles.get_own(session, user, slug))
    return Response(status_code=status.HTTP_204_NO_CONTENT)
