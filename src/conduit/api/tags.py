from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header
from sqlalchemy.orm import Session
from starlette.convertors import StringConvertor, register_url_convertor

from conduit.core.database import get_session
from conduit.core.retry import RetryOnDeletedRoute
from conduit.services import articles, tag_follows, tag_mutes, users


class _TagConvertor(StringConvertor):
    """Etiket `/` ve satır sonu dahil her karakteri içerebilir; `path` satır sonunu eşleştirmez."""

    regex = r"[\s\S]+"


register_url_convertor("tag", _TagConvertor())

router = APIRouter(route_class=RetryOnDeletedRoute)


# Oturum istemez; `Authorization` header'ı okunmaz.
@router.get("/tags")
def list_tags(session: Annotated[Session, Depends(get_session)]) -> dict[str, list[str] | dict[str, int]]:
    counts = articles.tags(session)
    return {"tags": list(counts), "tagCounts": counts}


@router.get("/tags/followed")
def list_followed_tags(
    session: Annotated[Session, Depends(get_session)], authorization: Annotated[str | None, Header()] = None
) -> dict[str, list[str]]:
    user = users.authenticate(session, authorization)
    return {"tags": tag_follows.followed(session, user)}


@router.get("/tags/muted")
def list_muted_tags(
    session: Annotated[Session, Depends(get_session)], authorization: Annotated[str | None, Header()] = None
) -> dict[str, list[str]]:
    user = users.authenticate(session, authorization)
    return {"tags": tag_mutes.muted(session, user)}


def _follow_response(tag: str, following: bool) -> dict[str, dict[str, Any]]:
    return {"tag": {"name": tag, "following": following}}


# Oturum isteğe bağlıdır; geçersiz token ziyaretçi sayılır.
@router.get("/tags/{tag:tag}/authors")
def list_tag_authors(
    tag: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, list[dict[str, Any]]]:
    viewer = users.identify(session, authorization)
    authors = [
        {"username": username, "image": image, "articlesCount": count}
        for username, image, count in articles.top_authors(session, tag, viewer)
    ]
    return {"authors": authors}


@router.post("/tags/{tag:tag}/follow")
def follow_tag(
    tag: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, dict[str, Any]]:
    # Kimlik kontrolü etiket doğrulamasından önce yapılır.
    user = users.authenticate(session, authorization)
    tag_follows.follow(session, user, tag)
    return _follow_response(tag, True)


@router.delete("/tags/{tag:tag}/follow")
def unfollow_tag(
    tag: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, dict[str, Any]]:
    user = users.authenticate(session, authorization)
    tag_follows.unfollow(session, user, tag)
    return _follow_response(tag, False)


def _mute_response(tag: str, muted: bool) -> dict[str, dict[str, Any]]:
    return {"tag": {"name": tag, "muted": muted}}


@router.post("/tags/{tag:tag}/mute")
def mute_tag(
    tag: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, dict[str, Any]]:
    # Kimlik kontrolü etiket doğrulamasından önce yapılır.
    user = users.authenticate(session, authorization)
    tag_mutes.mute(session, user, tag)
    return _mute_response(tag, True)


@router.delete("/tags/{tag:tag}/mute")
def unmute_tag(
    tag: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, dict[str, Any]]:
    user = users.authenticate(session, authorization)
    tag_mutes.unmute(session, user, tag)
    return _mute_response(tag, False)
