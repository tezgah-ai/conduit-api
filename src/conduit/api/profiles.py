from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header
from sqlalchemy.orm import Session

from conduit.api.formats import author_profile
from conduit.core.database import get_session
from conduit.core.retry import RetryOnDeletedRoute
from conduit.models.user import User
from conduit.services import articles, author_mutes, blocks, follows, users

router = APIRouter(route_class=RetryOnDeletedRoute)


def _profile_response(session: Session, viewer: User | None, user: User) -> dict[str, dict[str, Any]]:
    profile = author_profile(user, follows.is_following(session, viewer, user))
    # Adresler, sayı, soru tercihi, engel ve sessize alma durumu ile ortak takipçiler yalnızca profil cevabında bulunur;
    # `author` nesnelerine eklenmez.
    followers = follows.followers_count(session, user)
    blocking = blocks.is_blocking(session, viewer, user)
    muted = author_mutes.is_muting(session, viewer, user)
    count, usernames = follows.common_followers(session, viewer, user)
    common = {"count": count, "usernames": usernames}
    extra = {"links": user.links, "followersCount": followers, "blocking": blocking, "muted": muted}
    extra["acceptsQuestions"] = user.accepts_questions
    return {"profile": {**profile, **extra, "commonFollowers": common}}


# Username `/` içerebildiği için path parametreleri `:path` ile alınır.
# Oturum istemez. Aşağıdaki profil adresinden önce tanımlanır; yoksa `:path` bu adresi de yakalar.
@router.get("/profiles/{username:path}/article-years")
def read_article_years(
    username: str,
    session: Annotated[Session, Depends(get_session)],
) -> dict[str, list[dict[str, int]]]:
    user = users.get_by_username(session, username)
    return {"years": [{"year": year, "count": count} for year, count in articles.years(session, user)]}


# Oturum istemez; geçerli token yalnızca `following`, `blocking` ve `muted` değerlerini belirler.
@router.get("/profiles/{username:path}")
def read_profile(
    username: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, dict[str, Any]]:
    viewer = users.identify(session, authorization)
    return _profile_response(session, viewer, users.get_by_username(session, username))


@router.post("/profiles/{username:path}/follow")
def follow_profile(
    username: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, dict[str, Any]]:
    # Kimlik kontrolü kullanıcı kontrolünden önce yapılır.
    viewer = users.authenticate(session, authorization)
    user = users.get_by_username(session, username)
    follows.follow(session, viewer, user)
    return _profile_response(session, viewer, user)


@router.delete("/profiles/{username:path}/follow")
def unfollow_profile(
    username: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, dict[str, Any]]:
    viewer = users.authenticate(session, authorization)
    user = users.get_by_username(session, username)
    follows.unfollow(session, viewer, user)
    return _profile_response(session, viewer, user)


@router.post("/profiles/{username:path}/block")
def block_profile(
    username: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, dict[str, Any]]:
    # Kimlik kontrolü kullanıcı kontrolünden önce yapılır.
    viewer = users.authenticate(session, authorization)
    user = users.get_by_username(session, username)
    blocks.block(session, viewer, user)
    return _profile_response(session, viewer, user)


@router.delete("/profiles/{username:path}/block")
def unblock_profile(
    username: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, dict[str, Any]]:
    viewer = users.authenticate(session, authorization)
    user = users.get_by_username(session, username)
    blocks.unblock(session, viewer, user)
    return _profile_response(session, viewer, user)


@router.post("/profiles/{username:path}/mute")
def mute_profile(
    username: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, dict[str, Any]]:
    # Kimlik kontrolü kullanıcı kontrolünden önce yapılır.
    viewer = users.authenticate(session, authorization)
    user = users.get_by_username(session, username)
    author_mutes.mute(session, viewer, user)
    return _profile_response(session, viewer, user)


@router.delete("/profiles/{username:path}/mute")
def unmute_profile(
    username: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, dict[str, Any]]:
    viewer = users.authenticate(session, authorization)
    user = users.get_by_username(session, username)
    author_mutes.unmute(session, viewer, user)
    return _profile_response(session, viewer, user)


# Yalnızca isteği yapanın sessize aldığı yazarlar; sayfalanmaz.
@router.get("/user/muted-authors")
def list_muted_authors(
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, list[str]]:
    user = users.authenticate(session, authorization)
    return {"authors": author_mutes.muted(session, user)}
