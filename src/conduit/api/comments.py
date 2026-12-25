from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, Header, Response, status
from sqlalchemy.orm import Session

from conduit.api.formats import author_profile, timestamp
from conduit.core.database import get_session
from conduit.models.comment import Comment
from conduit.services import articles, comments, users

router = APIRouter()


def _comment(comment: Comment) -> dict[str, Any]:
    return {
        "id": comment.id,
        "createdAt": timestamp(comment.created_at),
        "updatedAt": timestamp(comment.updated_at),
        "body": comment.body,
        "author": author_profile(comment.author),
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
    article = articles.get(session, slug)
    return {"comment": _comment(comments.create(session, article, user, body))}


# Oturum istemez; `Authorization` header'ı okunmaz.
@router.get("/articles/{slug}/comments")
def list_comments(slug: str, session: Annotated[Session, Depends(get_session)]) -> dict[str, list[dict[str, Any]]]:
    article = articles.get(session, slug)
    return {"comments": [_comment(comment) for comment in comments.list_for(session, article)]}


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
    article = articles.get(session, slug)
    comments.delete(session, article, user, comment_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
