"""Kayıtlı aramalar."""
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, Header, Response, status
from sqlalchemy import Row
from sqlalchemy.orm import Session

from conduit.core.database import get_session
from conduit.services import saved_searches, users

router = APIRouter()


def saved_search_values(row: Row) -> dict[str, str | bool | None]:
    return {"name": row.name, "q": row.q, "period": row.period, "sort": row.sort, "notify": row.notify}


def _saved_search(row: Row) -> dict[str, Any]:
    return {"id": row.id, **saved_search_values(row)}


# Sayfalanmaz: kullanıcının en çok 10 araması vardır.
@router.get("/user/saved-searches")
def list_saved_searches(
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, list[dict[str, Any]]]:
    user = users.authenticate(session, authorization)
    return {"savedSearches": [_saved_search(row) for row in saved_searches.find(session, user)]}


@router.post("/user/saved-searches", status_code=status.HTTP_201_CREATED)
def create_saved_search(
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
    body: Annotated[Any, Body()] = None,
) -> dict[str, dict[str, Any]]:
    # Kimlik kontrolü alan doğrulamasından önce yapılır.
    user = users.authenticate(session, authorization)
    return {"savedSearch": _saved_search(saved_searches.create(session, user, body))}


@router.put("/user/saved-searches/{search_id}")
def rename_saved_search(
    search_id: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
    body: Annotated[Any, Body()] = None,
) -> dict[str, dict[str, Any]]:
    user = users.authenticate(session, authorization)
    return {"savedSearch": _saved_search(saved_searches.rename(session, user, search_id, body))}


@router.put("/user/saved-searches/{search_id}/notification")
def set_saved_search_notification(
    search_id: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
    body: Annotated[Any, Body()] = None,
) -> dict[str, dict[str, Any]]:
    user = users.authenticate(session, authorization)
    return {"savedSearch": _saved_search(saved_searches.set_notify(session, user, search_id, body))}


@router.delete("/user/saved-searches/{search_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_saved_search(
    search_id: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> Response:
    user = users.authenticate(session, authorization)
    saved_searches.delete(session, user, search_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
