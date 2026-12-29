"""Okuma listeleri ve listeye yazı ekleme/çıkarma; listedeki yazıların okunması (paylaşım linkiyle okuma dahil) `api.articles` içindedir."""
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, Header, Response, status
from sqlalchemy import Row
from sqlalchemy.orm import Session

from conduit.core.database import get_session
from conduit.core.retry import RetryOnDeletedRoute
from conduit.services import articles, list_share_links, reading_lists, users

router = APIRouter(route_class=RetryOnDeletedRoute)


def _list(list_id: int, name: str, articles_count: int) -> dict[str, Any]:
    return {"id": list_id, "name": name, "articlesCount": articles_count}


def list_summary(row: Row) -> dict[str, Any]:
    return _list(row.id, row.name, row.articles_count)


# Sayfalanmaz. `article` verilirse her listede `hasArticle` de döner.
@router.get("/user/lists")
def list_reading_lists(
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
    article: str | None = None,
) -> dict[str, Any]:
    user = users.authenticate(session, authorization)
    found = reading_lists.find(session, user, article)
    if article is None:
        return {"lists": [list_summary(row) for row in found]}
    return {"lists": [{**list_summary(row), "hasArticle": row.has_article} for row in found]}


@router.post("/user/lists", status_code=status.HTTP_201_CREATED)
def create_reading_list(
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
    body: Annotated[Any, Body()] = None,
) -> dict[str, dict[str, Any]]:
    # Kimlik kontrolü alan doğrulamasından önce yapılır.
    user = users.authenticate(session, authorization)
    list_id, name = reading_lists.create(session, user, body)
    return {"list": _list(list_id, name, 0)}


# Liste adreslerinde sıra: kimlik, liste sahipliği, gerisi.
@router.put("/user/lists/{list_id}")
def rename_reading_list(
    list_id: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
    body: Annotated[Any, Body()] = None,
) -> dict[str, dict[str, Any]]:
    user = users.authenticate(session, authorization)
    return {"list": list_summary(reading_lists.rename(session, user, list_id, body))}


@router.delete("/user/lists/{list_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_reading_list(
    list_id: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> Response:
    user = users.authenticate(session, authorization)
    reading_lists.delete(session, user, list_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def _own_list_id(session: Session, authorization: str | None, list_id: str) -> int:
    # Sıra: kimlik, liste sahipliği.
    user = users.authenticate(session, authorization)
    return reading_lists.get(session, user, list_id).id


def _share_link_response(token: str | None) -> dict[str, dict[str, str] | None]:
    return {"shareLink": None if token is None else {"token": token}}


@router.get("/user/lists/{list_id}/share-link")
def read_list_share_link(
    list_id: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, dict[str, str] | None]:
    found_id = _own_list_id(session, authorization, list_id)
    return _share_link_response(list_share_links.get_token(session, found_id))


@router.post("/user/lists/{list_id}/share-link")
def create_list_share_link(
    list_id: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, dict[str, str] | None]:
    found_id = _own_list_id(session, authorization, list_id)
    return _share_link_response(list_share_links.create(session, found_id))


@router.delete("/user/lists/{list_id}/share-link", status_code=status.HTTP_204_NO_CONTENT)
def revoke_list_share_link(
    list_id: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> Response:
    list_share_links.revoke(session, _own_list_id(session, authorization, list_id))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/user/lists/{list_id}/articles/{slug}")
def add_to_reading_list(
    list_id: str,
    slug: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, dict[str, Any]]:
    # Sıra: kimlik, liste sahipliği, yayımlanmış makale.
    user = users.authenticate(session, authorization)
    found_id = reading_lists.get(session, user, list_id).id
    article = articles.get_published(session, slug)
    return {"list": list_summary(reading_lists.add_article(session, user, found_id, article))}


@router.delete("/user/lists/{list_id}/articles/{slug}")
def remove_from_reading_list(
    list_id: str,
    slug: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, dict[str, Any]]:
    user = users.authenticate(session, authorization)
    found_id = reading_lists.get(session, user, list_id).id
    article = articles.get_published(session, slug)
    return {"list": list_summary(reading_lists.remove_article(session, user, found_id, article))}
