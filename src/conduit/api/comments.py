from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, Header, Response, status
from sqlalchemy.orm import Session

from conduit.api.formats import author_profile, timestamp
from conduit.core.database import get_session
from conduit.core.retry import RetryOnDeletedRoute
from conduit.models.comment import Comment
from conduit.services import articles, comments, follows, users

router = APIRouter(route_class=RetryOnDeletedRoute)


def _comment(comment: Comment, following: bool = False) -> dict[str, Any]:
    return {
        "id": comment.id,
        "createdAt": timestamp(comment.created_at),
        "updatedAt": timestamp(comment.updated_at),
        "body": comment.body,
        "editedAt": None if comment.edited_at is None else timestamp(comment.edited_at),
        "hidden": comment.hidden,
        "parentId": comment.parent_id,
        "author": author_profile(comment.author, following),
    }


@router.post("/articles/{slug}/comments", status_code=status.HTTP_201_CREATED)
def create_comment(
    slug: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
    body: Annotated[Any, Body()] = None,
) -> dict[str, dict[str, Any]]:
    # Sıra: kimlik, makale, yorumlara açıklık, alanlar.
    user = users.authenticate(session, authorization)
    article = articles.get_published(session, slug)
    return {"comment": _comment(comments.create(session, article, user, body))}


@router.post("/articles/{slug}/comments/{comment_id}/replies", status_code=status.HTTP_201_CREATED)
def create_reply(
    slug: str,
    comment_id: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
    body: Annotated[Any, Body()] = None,
) -> dict[str, dict[str, Any]]:
    # Sıra: kimlik, makale, yorumlara açıklık, engel, yorum, cevap olup olmadığı, alanlar.
    user = users.authenticate(session, authorization)
    article = articles.get_published(session, slug)
    return {"comment": _comment(comments.reply(session, article, user, comment_id, body))}


# Oturum istemez; geçerli token gizli yorumların görünürlüğünü ve `author.following` değerini belirler.
@router.get("/articles/{slug}/comments")
def list_comments(
    slug: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, list[dict[str, Any]]]:
    viewer = users.identify(session, authorization)
    article = articles.get_published(session, slug)
    found = comments.list_for(session, article, viewer)
    followed = follows.following_ids(session, viewer, (comment.author_id for comment in found))
    return {"comments": [_comment(comment, comment.author_id in followed) for comment in found]}


@router.put("/articles/{slug}/comments/{comment_id}")
def update_comment(
    slug: str,
    comment_id: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
    body: Annotated[Any, Body()] = None,
) -> dict[str, dict[str, Any]]:
    # Sıra: kimlik, makale, yorum, sahiplik, alanlar.
    user = users.authenticate(session, authorization)
    article = articles.get_published(session, slug)
    # Yalnızca sahibi düzenler; kullanıcı kendini takip edemediği için `following` yanlıştır.
    return {"comment": _comment(comments.update(session, article, user, comment_id, body))}


def _set_hidden(
    session: Session, authorization: str | None, slug: str, comment_id: str, hidden: bool
) -> dict[str, dict[str, Any]]:
    # Sıra: kimlik, makale, yorum, makale yazarlığı.
    user = users.authenticate(session, authorization)
    article = articles.get_published(session, slug)
    comment = comments.set_hidden(session, article, user, comment_id, hidden)
    followed = follows.following_ids(session, user, [comment.author_id])
    return {"comment": _comment(comment, comment.author_id in followed)}


@router.post("/articles/{slug}/comments/{comment_id}/hide")
def hide_comment(
    slug: str,
    comment_id: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, dict[str, Any]]:
    return _set_hidden(session, authorization, slug, comment_id, True)


@router.delete("/articles/{slug}/comments/{comment_id}/hide")
def unhide_comment(
    slug: str,
    comment_id: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, dict[str, Any]]:
    return _set_hidden(session, authorization, slug, comment_id, False)


@router.delete("/articles/{slug}/comments/{comment_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_comment(
    slug: str,
    # Metin olarak alınır: sayı olmayan değer de `{"errors": ...}` biçiminde 404 döner.
    comment_id: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> Response:
    # Sıra: kimlik, makale, yorum, yetki (yorum sahibi ya da makale yazarı).
    user = users.authenticate(session, authorization)
    article = articles.get_published(session, slug)
    comments.delete(session, article, user, comment_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
