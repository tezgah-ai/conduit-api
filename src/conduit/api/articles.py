from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, Header, Response, status
from sqlalchemy.orm import Session

from conduit.api.formats import author_profile, timestamp
from conduit.core.database import get_session
from conduit.models.article import Article
from conduit.services import articles, follows, users

router = APIRouter()


def _article_summary(article: Article, following: bool = False) -> dict[str, Any]:
    """Makalenin `body` dışındaki alanları (listedeki biçim)."""
    return {
        "slug": article.slug,
        "title": article.title,
        "description": article.description,
        "tagList": article.tag_list,
        "createdAt": timestamp(article.created_at),
        "updatedAt": timestamp(article.updated_at),
        # Favorileme henüz yok.
        "favorited": False,
        "favoritesCount": 0,
        "author": author_profile(article.author, following),
    }


def _article_response(article: Article, following: bool = False) -> dict[str, dict[str, Any]]:
    return {"article": {**_article_summary(article, following), "body": article.body}}


# Oturum istemez; geçerli token yalnızca `author.following` değerini belirler.
@router.get("/articles")
def list_articles(
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
    tag: str | None = None,
    author: str | None = None,
    # Metin olarak alınır: hatalı değer `{"errors": ...}` biçiminde 422 döner.
    limit: str | None = None,
    offset: str | None = None,
) -> dict[str, Any]:
    viewer = users.identify(session, authorization)
    found, total = articles.search(session, tag, author, limit, offset)
    # Bütün yazarlar için tek sorgu.
    followed = follows.following_ids(session, viewer, (article.author_id for article in found))
    summaries = [_article_summary(article, article.author_id in followed) for article in found]
    return {"articles": summaries, "articlesCount": total}


@router.post("/articles", status_code=status.HTTP_201_CREATED)
def create_article(
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
    body: Annotated[Any, Body()] = None,
) -> dict[str, dict[str, Any]]:
    # Kimlik kontrolü alan doğrulamasından önce yapılır.
    user = users.authenticate(session, authorization)
    return _article_response(articles.create(session, user, body))


# Oturum istemez; geçerli token yalnızca `author.following` değerini belirler.
@router.get("/articles/{slug}")
def read_article(
    slug: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, dict[str, Any]]:
    viewer = users.identify(session, authorization)
    article = articles.get(session, slug)
    return _article_response(article, follows.is_following(session, viewer, article.author))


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
