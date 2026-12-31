from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, Header, Response, status
from sqlalchemy.orm import Session

from conduit.api.formats import author_profile, timestamp
from conduit.core.database import get_session
from conduit.core.retry import RetryOnDeletedRoute
from conduit.models.comment import Comment
from conduit.models.user import User
from conduit.services import articles, comments, follows, users

router = APIRouter(route_class=RetryOnDeletedRoute)


def _comment(comment: Comment, following: bool = False) -> dict[str, Any]:
    """`likesCount`, `liked` ve `reported` yeni yorumun değerleridir; var olan yorum `_comments` ile döner."""
    return {
        "id": comment.id,
        "createdAt": timestamp(comment.created_at),
        "updatedAt": timestamp(comment.updated_at),
        "body": comment.body,
        "editedAt": None if comment.edited_at is None else timestamp(comment.edited_at),
        "hidden": comment.hidden,
        "picked": comment.picked,
        "parentId": comment.parent_id,
        "likesCount": 0,
        "liked": False,
        "reported": False,
        "author": author_profile(comment.author, following),
    }


def _comments(session: Session, found: list[Comment], viewer: User | None) -> list[dict[str, Any]]:
    """Var olan yorumların cevap biçimi; `viewer` isteği yapandır. Sorgu sayısı yorum sayısıyla artmaz."""
    followed = follows.following_ids(session, viewer, (comment.author_id for comment in found))
    # Yazarlar beğeni ve şikâyet sorgularından önce okunur: arada silinen hesap cevapta boş yazar bırakmaz.
    bodies = [_comment(comment, comment.author_id in followed) for comment in found]
    ids = [body["id"] for body in bodies]
    counts = comments.like_counts(session, ids)
    liked = comments.liked_ids(session, viewer, ids)
    reported = comments.reported_ids(session, viewer, ids)
    return [
        {
            **body,
            "likesCount": counts.get(body["id"], 0),
            "liked": body["id"] in liked,
            "reported": body["id"] in reported,
        }
        for body in bodies
    ]


# Yalnızca isteği yapanın yorum ve cevapları.
@router.get("/user/comments")
def list_own_comments(
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
    limit: str | None = None,
    offset: str | None = None,
) -> dict[str, Any]:
    # Kimlik kontrolü parametre doğrulamasından önce yapılır.
    user = users.authenticate(session, authorization)
    found, total = comments.find_own(session, user, limit, offset)
    own = [
        {
            "id": row.id,
            "body": row.body,
            "createdAt": timestamp(row.created_at),
            "hidden": row.hidden,
            "article": {"slug": row.slug, "title": row.title, "author": {"username": row.username}},
        }
        for row in found
    ]
    return {"comments": own, "commentsCount": total}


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
    return {"comments": _comments(session, comments.list_for(session, article, viewer), viewer)}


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
    comment = comments.update(session, article, user, comment_id, body)
    return {"comment": _comments(session, [comment], user)[0]}


def _set_hidden(
    session: Session, authorization: str | None, slug: str, comment_id: str, hidden: bool
) -> dict[str, dict[str, Any]]:
    # Sıra: kimlik, makale, yorum, makale yazarlığı.
    user = users.authenticate(session, authorization)
    article = articles.get_published(session, slug)
    comment = comments.set_hidden(session, article, user, comment_id, hidden)
    return {"comment": _comments(session, [comment], user)[0]}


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


def _set_picked(
    session: Session, authorization: str | None, slug: str, comment_id: str, picked: bool
) -> dict[str, dict[str, Any]]:
    # Sıra: kimlik, makale, yorum, makale yazarlığı, cevap ve gizli olup olmadığı.
    user = users.authenticate(session, authorization)
    article = articles.get_published(session, slug)
    comment = comments.set_picked(session, article, user, comment_id, picked)
    return {"comment": _comments(session, [comment], user)[0]}


@router.post("/articles/{slug}/comments/{comment_id}/pick")
def pick_comment(
    slug: str,
    comment_id: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, dict[str, Any]]:
    return _set_picked(session, authorization, slug, comment_id, True)


@router.delete("/articles/{slug}/comments/{comment_id}/pick")
def unpick_comment(
    slug: str,
    comment_id: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, dict[str, Any]]:
    return _set_picked(session, authorization, slug, comment_id, False)


def _set_liked(
    session: Session, authorization: str | None, slug: str, comment_id: str, liked: bool
) -> dict[str, dict[str, Any]]:
    # Sıra: kimlik, makale, görülebilen yorum, sahiplik.
    user = users.authenticate(session, authorization)
    article = articles.get_published(session, slug)
    comment = comments.set_liked(session, article, user, comment_id, liked)
    return {"comment": _comments(session, [comment], user)[0]}


@router.post("/articles/{slug}/comments/{comment_id}/like")
def like_comment(
    slug: str,
    comment_id: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, dict[str, Any]]:
    return _set_liked(session, authorization, slug, comment_id, True)


@router.delete("/articles/{slug}/comments/{comment_id}/like")
def unlike_comment(
    slug: str,
    comment_id: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, dict[str, Any]]:
    return _set_liked(session, authorization, slug, comment_id, False)


@router.post("/articles/{slug}/comments/{comment_id}/reports", status_code=status.HTTP_201_CREATED)
def report_comment(
    slug: str,
    comment_id: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
    body: Annotated[Any, Body()] = None,
) -> dict[str, dict[str, str]]:
    # Sıra: kimlik, makale, görülebilen yorum, sahiplik ve makale yazarlığı, neden, tekrar.
    user = users.authenticate(session, authorization)
    article = articles.get_published(session, slug)
    return {"report": {"reason": comments.report(session, article, user, comment_id, body)}}


@router.get("/articles/{slug}/comment-reports")
def list_comment_reports(
    slug: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, list[dict[str, Any]]]:
    # Sıra: kimlik, makale, makale yazarlığı. Cevapta şikâyet edeni tanıtan bilgi yoktur.
    user = users.authenticate(session, authorization)
    article = articles.get_published(session, slug)
    reports = comments.open_reports(session, article, user)
    return {"reports": [{"commentId": comment_id, "reasons": reasons} for comment_id, reasons in reports.items()]}


@router.delete("/articles/{slug}/comments/{comment_id}/reports", status_code=status.HTTP_204_NO_CONTENT)
def close_comment_reports(
    slug: str,
    comment_id: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> Response:
    # Sıra: kimlik, makale, yorum, makale yazarlığı.
    user = users.authenticate(session, authorization)
    article = articles.get_published(session, slug)
    comments.close_reports(session, article, user, comment_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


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
