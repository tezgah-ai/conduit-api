from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, Header, Response, status
from sqlalchemy.orm import Session

from conduit.api.formats import author_profile, timestamp
from conduit.core.database import get_session
from conduit.models.comment import Comment
from conduit.services import articles, comments, follows, users

router = APIRouter()


def _comment(comment: Comment, following: bool = False) -> dict[str, Any]:
    return {
        "id": comment.id,
        "createdAt": timestamp(comment.created_at),
        "updatedAt": timestamp(comment.updated_at),
        "body": comment.body,
        "author": author_profile(comment.author, following),
    }


@router.post("/articles/{slug}/comments", status_code=status.HTTP_201_CREATED)
def create_comment(
    slug: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
    body: Annotated[Any, Body()] = None,
) -> dict[str, dict[str, Any]]:
    # Sıra: kimlik, makale, alanlar.
    user = users.authenticate(session, authorization)
    article = articles.get_published(session, slug)
    return {"comment": _comment(comments.create(session, article, user, body))}


# Oturum istemez; geçerli token yalnızca `author.following` değerini belirler.
@router.get("/articles/{slug}/comments")
def list_comments(
    slug: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, list[dict[str, Any]]]:
    viewer = users.identify(session, authorization)
    article = articles.get_published(session, slug)
    found = comments.list_for(session, article)
    followed = follows.following_ids(session, viewer, (comment.author_id for comment in found))
    return {"comments": [_comment(comment, comment.author_id in followed) for comment in found]}


@router.delete("/articles/{slug}/comments/{comment_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_comment(
    slug: str,
    # Metin olarak alınır: sayı olmayan değer de `{"errors": ...}` biçiminde 404 döner.
    comment_id: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> Response:
    # Sıra: kimlik, makale, yorum, sahiplik.
    user = users.authenticate(session, authorization)
    article = articles.get_published(session, slug)
    comments.delete(session, article, user, comment_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
