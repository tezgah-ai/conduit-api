"""Takip edilen yazar grupları ve gruba yazar ekleme/çıkarma; grubun yazıları `api.articles` içindedir."""
from dataclasses import asdict
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, Header, Response, status
from sqlalchemy.orm import Session

from conduit.core.database import get_session
from conduit.core.retry import RetryOnDeletedRoute
from conduit.services import follow_groups, users

router = APIRouter(route_class=RetryOnDeletedRoute)


# Sayfalanmaz: en çok 10 grup vardır.
@router.get("/user/groups")
def list_follow_groups(
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, list[dict[str, Any]]]:
    user = users.authenticate(session, authorization)
    return {"groups": [asdict(group) for group in follow_groups.find(session, user)]}


@router.post("/user/groups", status_code=status.HTTP_201_CREATED)
def create_follow_group(
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
    body: Annotated[Any, Body()] = None,
) -> dict[str, dict[str, Any]]:
    # Kimlik kontrolü alan doğrulamasından önce yapılır.
    user = users.authenticate(session, authorization)
    return {"group": asdict(follow_groups.create(session, user, body))}


# Grup adreslerinde sıra: kimlik, grup sahipliği, gerisi.
@router.put("/user/groups/{group_id}")
def rename_follow_group(
    group_id: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
    body: Annotated[Any, Body()] = None,
) -> dict[str, dict[str, Any]]:
    user = users.authenticate(session, authorization)
    return {"group": asdict(follow_groups.rename(session, user, group_id, body))}


@router.delete("/user/groups/{group_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_follow_group(
    group_id: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> Response:
    user = users.authenticate(session, authorization)
    follow_groups.delete(session, user, group_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# Username `/` içerebildiği için `:path` ile alınır.
@router.post("/user/groups/{group_id}/authors/{username:path}")
def add_to_follow_group(
    group_id: str,
    username: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, dict[str, Any]]:
    # Sıra: kimlik, grup sahipliği, kullanıcı, takip.
    user = users.authenticate(session, authorization)
    found_id = follow_groups.get(session, user, group_id).id
    author = users.get_by_username(session, username)
    return {"group": asdict(follow_groups.add_author(session, user, found_id, author))}


@router.delete("/user/groups/{group_id}/authors/{username:path}")
def remove_from_follow_group(
    group_id: str,
    username: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, dict[str, Any]]:
    user = users.authenticate(session, authorization)
    found_id = follow_groups.get(session, user, group_id).id
    author = users.get_by_username(session, username)
    return {"group": asdict(follow_groups.remove_author(session, user, found_id, author))}
